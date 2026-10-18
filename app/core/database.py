from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from app.core.config import settings
from app.core.logger import logger

try:
    from supabase import Client, create_client
except ImportError:
    Client = Any  # type: ignore[assignment,misc]
    create_client = None  # type: ignore[assignment]

if TYPE_CHECKING:
    from supabase import Client

_supabase_client: Optional[Client] = None


def _use_pooled_http1(client: "Client") -> None:
    """Give the database (PostgREST) client a pooled HTTP/1.1 connection.

    supabase-py opens one HTTP/2 connection for all queries. FastAPI runs sync
    endpoints on a thread pool, and httpcore's sync HTTP/2 connection is not
    safe to share across threads: concurrent queries queue behind each other
    and can hang. A pool of HTTP/1.1 connections lets each thread run its own
    query in parallel. Base URL, headers (API key) and timeout are kept.
    """
    try:
        import httpx

        pg = client.postgrest
        old = pg.session
        limits = httpx.Limits(max_connections=40, max_keepalive_connections=20, keepalive_expiry=60.0)
        pg.session = httpx.Client(
            base_url=old.base_url,
            headers=old.headers,
            # A stalled TLS handshake fails fast and is retried on a new connection
            # (transport retries cover connect errors only, never a sent query).
            timeout=httpx.Timeout(old.timeout.read or 120.0, connect=8.0),
            follow_redirects=True,
            transport=httpx.HTTPTransport(http2=False, retries=2, limits=limits),
        )
        old.close()
    except Exception as e:  # noqa: BLE001 — keep the default client if anything differs
        logger.warning(f"Could not switch PostgREST to pooled HTTP/1.1, using the default client: {e}")


def get_supabase_client() -> Optional[Client]:
    """
    Returns an initialized Supabase Client if credentials are provided in settings,
    or None if running in local mock fallback mode.
    """
    global _supabase_client

    if _supabase_client is not None:
        return _supabase_client

    if not settings.is_supabase_configured:
        logger.info("Supabase is not configured. Backend will operate in local mock data mode.")
        return None

    if create_client is None:
        logger.warning("supabase-py library is not installed. Falling back to local mock data mode.")
        return None

    try:
        api_key = settings.SUPABASE_SERVICE_ROLE_KEY or settings.SUPABASE_KEY
        _supabase_client = create_client(settings.SUPABASE_URL, api_key)
        _use_pooled_http1(_supabase_client)
        logger.info("Successfully initialized connection to Supabase.")
        return _supabase_client
    except Exception as e:
        logger.error(f"Failed to connect to Supabase: {e}.")
        return None


def new_auth_client() -> Optional[Client]:
    """A throwaway client for password sign-in.

    supabase-py stores a signed-in session on the client it was called on and
    switches that client's database Authorization header to the user's token.
    Signing in on the shared service-role client would therefore make every
    later backend query run as that user (role ``authenticated``), which breaks
    backend-only tables and leaks one user's identity into all requests. Use a
    fresh client for auth calls and discard it.
    """
    if not settings.is_supabase_configured or create_client is None:
        return None
    try:
        return create_client(settings.SUPABASE_URL, settings.SUPABASE_KEY or settings.SUPABASE_SERVICE_ROLE_KEY)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to create Supabase auth client: {e}.")
        return None
