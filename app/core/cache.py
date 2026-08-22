import time
from typing import Any, Callable, Dict, Optional, Tuple, TypeVar, cast
from functools import wraps
import threading

_lock = threading.Lock()
_cache: Dict[str, Tuple[float, Any]] = {}

F = TypeVar("F", bound=Callable[..., Any])


def ttl_cache(ttl_seconds: float = 10.0) -> Callable[[F], F]:
    """
    Thread-safe in-memory TTL (Time-To-Live) cache decorator for synchronous functions.
    Prevents redundant database queries on repeated/concurrent calls.
    """
    def decorator(func: F) -> F:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            key_parts = [func.__name__]
            if args:
                key_parts.extend(str(a) for a in args)
            if kwargs:
                key_parts.extend(f"{k}={v}" for k, v in sorted(kwargs.items()))
            cache_key = ":".join(key_parts)

            now = time.time()
            with _lock:
                if cache_key in _cache:
                    expiry, val = _cache[cache_key]
                    if now < expiry:
                        return val

            result = func(*args, **kwargs)

            with _lock:
                _cache[cache_key] = (now + ttl_seconds, result)
            return result
        return cast(F, wrapper)
    return decorator


def clear_cache(prefix: Optional[str] = None) -> None:
    """Clear all or specific cached items (e.g. after database writes)."""
    global _cache
    with _lock:
        if prefix is None:
            _cache.clear()
        else:
            _cache = {k: v for k, v in _cache.items() if not k.startswith(prefix)}
