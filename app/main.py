import asyncio
import time
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.cache import clear_cache
from app.api.router import api_router
from app.core.config import settings
from app.core.logger import logger
from app.core.database import get_supabase_client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Application startup and shutdown event handler.
    """
    logger.info(f"Starting {settings.PROJECT_NAME} v{settings.VERSION} [{settings.ENV}]")
    supabase = get_supabase_client()
    if supabase:
        logger.info("Supabase client initialized successfully.")
    else:
        logger.info("Operating in standalone mock data mode.")
    scan_task = None
    if supabase and settings.ENV.lower() not in {"test", "testing"}:
        # The interval is an admin setting (0 = off) and is re-read every cycle.
        scan_task = asyncio.create_task(_prediction_scheduler())
        logger.info("Emerging-hazard prediction scheduler started.")
        # Prepare the Copilot "Today's briefing" so the first sign-in shows it at once.
        from app.services.copilot.copilot_service import warm_cache
        asyncio.create_task(asyncio.to_thread(warm_cache))
        # Keep the earthquake/heatwave watch warm: the heatwave check reads every
        # district's forecast (~30 s), so the national SITREP should not wait for it.
        met_task = asyncio.create_task(_met_watch_refresher())
    yield
    if scan_task:
        scan_task.cancel()
        met_task.cancel()
    logger.info(f"Shutting down {settings.PROJECT_NAME}...")


_SCHEDULER_IDLE_CHECK_SECONDS = 300
_MET_WATCH_REFRESH_SECONDS = 170 * 60  # just under the 3 h heatwave cache


async def _met_watch_refresher() -> None:
    """Refresh the MET earthquake and heatwave watch in a worker thread before its cache expires."""
    from app.services.intelligence import met_hazards

    await asyncio.sleep(20)  # let the app finish starting
    while True:
        try:
            await asyncio.to_thread(met_hazards.refresh)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"MET hazard watch refresh error: {exc}")
        await asyncio.sleep(_MET_WATCH_REFRESH_SECONDS)


async def _prediction_scheduler() -> None:
    """Run the prediction scan periodically in a worker thread (never blocks the loop).

    The interval comes from the PREDICTION_SCAN_INTERVAL_MINUTES admin setting and
    is read again before every wait, so a change applies from the next cycle.
    While it is 0 (off) the loop only re-checks the setting every 5 minutes.
    """
    from app.services.intelligence.prediction_service import run_scan
    from app.services.system.settings_service import setting

    await asyncio.sleep(30)  # let the app finish starting
    while True:
        interval = int(await asyncio.to_thread(setting, "PREDICTION_SCAN_INTERVAL_MINUTES") or 0)
        if interval <= 0:
            await asyncio.sleep(_SCHEDULER_IDLE_CHECK_SECONDS)
            continue
        try:
            result = await asyncio.to_thread(run_scan)
            logger.info(f"Scheduled prediction scan: {result}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Scheduled prediction scan error: {exc}")
        await asyncio.sleep(interval * 60)


def create_application() -> FastAPI:
    """
    FastAPI Application Factory.
    """
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        description="Backend API for Vanguard Emergency Disaster Management System",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # -------------------------------------------------------------
    # CORS Middleware
    # -------------------------------------------------------------
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Data-Stale", "X-Data-Fetched-At"],
    )

    # -------------------------------------------------------------
    # Request Tracing & Observability Middleware
    # -------------------------------------------------------------
    @app.middleware("http")
    async def observability_middleware(request: Request, call_next: Callable[[Request], Any]) -> Response:
        request_id = str(uuid.uuid4())[:8]
        start_time = time.perf_counter()

        client_ip = request.client.host if request.client else "unknown"
        method = request.method
        path = request.url.path

        try:
            response: Response = await call_next(request)
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            # Reads are cached for a few seconds; any successful write drops them.
            if method in {"POST", "PUT", "PATCH", "DELETE"} and response.status_code < 400:
                clear_cache()

            response.headers["X-Request-ID"] = request_id
            response.headers["X-Response-Time-Ms"] = str(duration_ms)

            logger.info(
                f"[{request_id}] {method} {path} completed with {response.status_code} in {duration_ms}ms (client: {client_ip})"
            )
            return response
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            logger.error(
                f"[{request_id}] {method} {path} failed after {duration_ms}ms with error: {exc}",
                exc_info=True,
            )
            origin = request.headers.get("origin", "")
            cors_headers: dict[str, str] = {
                "X-Request-ID": request_id,
                "X-Response-Time-Ms": str(duration_ms),
            }
            # Re-apply CORS headers so the browser can read the error body.
            # CORSMiddleware only wraps call_next responses; caught exceptions bypass it.
            if origin:
                allowed = settings.cors_origins_list
                if "*" in allowed or origin in allowed:
                    cors_headers["Access-Control-Allow-Origin"] = origin
                    cors_headers["Access-Control-Allow-Credentials"] = "true"
            return JSONResponse(
                status_code=500,
                content={
                    "error": "Internal Server Error",
                    "request_id": request_id,
                    "message": "An unexpected error occurred during request processing.",
                },
                headers=cors_headers,
            )

    # -------------------------------------------------------------
    # Base Root and Health Endpoints
    # -------------------------------------------------------------
    @app.get("/", tags=["Health & Status"])
    async def root() -> dict[str, Any]:
        return {
            "name": settings.PROJECT_NAME,
            "version": settings.VERSION,
            "status": "operational",
            "environment": settings.ENV,
            "docs": "/docs",
        }

    @app.get("/health", tags=["Health & Status"])
    async def health_check() -> dict[str, Any]:
        supabase_ready = settings.is_supabase_configured
        return {
            "status": "healthy",
            "database_mode": "supabase" if supabase_ready else "mock_data",
            "timestamp": time.time(),
        }

    # -------------------------------------------------------------
    # Register API Routes
    # -------------------------------------------------------------
    app.include_router(api_router, prefix="/api")

    return app


app = create_application()
