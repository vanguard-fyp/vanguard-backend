"""
Vanguard Backend Entrypoint
Delegates application lifecycle and routing to the modular `app` package.
"""
from app.main import app, create_application
from app.core.config import settings

__all__ = ["app", "create_application"]

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=(settings.ENV == "development"),
    )
