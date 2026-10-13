from typing import Optional
from app.core.config import settings
from app.core.logger import logger

try:
    from supabase import Client, create_client
except ImportError:
    Client = None  # type: ignore[assignment,misc]
    create_client = None  # type: ignore[assignment]

_supabase_client: Optional[Client] = None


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
