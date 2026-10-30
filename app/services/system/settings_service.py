"""Operational thresholds an administrator can tune at runtime.

Every setting here already drives real behaviour; its default is the value the
code used before (from agent/app settings or the module constant), so a missing
row changes nothing. Overrides live in ``system_settings`` (backend-only table,
one row per changed setting with who changed it and when) and are validated
against the bounds below.

Readers call :func:`setting`. Overrides are cached for ``CACHE_SECONDS`` so a
change takes effect within a minute everywhere without a restart; if the table
cannot be read, the last good values (or the defaults) are used.
"""

from typing import cast

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from fastapi import HTTPException

from app.core.logger import logger
from app.services.base import get_myr_now_iso, require_supabase

TABLE = "system_settings"
CACHE_SECONDS = 60.0


def _agent(name: str) -> Callable[[], Any]:
    def get() -> Any:
        from agent.config.settings import agent_settings

        return getattr(agent_settings, name)

    return get


def _app(name: str) -> Callable[[], Any]:
    def get() -> Any:
        from app.core.config import settings

        return getattr(settings, name)

    return get


def _const(value: Any) -> Callable[[], Any]:
    return lambda: value


# Haze trigger: AQI category boundary → 24-h mean PM2.5 (µg/m³), US EPA breakpoints.
HAZE_AQI_TO_PM25 = {101: 35.5, 151: 55.5, 201: 125.5}


@dataclass(frozen=True)
class SettingDef:
    key: str
    group: Literal["early_warning", "hazard", "workflow"]
    label: str
    unit: str
    kind: Literal["int", "float", "choice"]
    default: Callable[[], Any]
    help: str
    minimum: float | None = None
    maximum: float | None = None
    step: float = 1
    options: tuple[tuple[Any, str], ...] = field(default_factory=tuple)


REGISTRY: tuple[SettingDef, ...] = (
    # --- A. Early warning --------------------------------------------------------
    SettingDef(
        "PREDICTION_SCORE_THRESHOLD", "early_warning", "Alert threshold", "/ 100", "int",
        _agent("PREDICTION_SCORE_THRESHOLD"),
        "Lower shows more warnings, higher shows fewer.",
        minimum=30, maximum=90,
    ),
    SettingDef(
        "PREDICTION_RADIUS_KM", "early_warning", "Watch radius", "km", "float",
        _agent("PREDICTION_RADIUS_KM"),
        "How far away an alert can be.",
        minimum=10, maximum=300, step=5,
    ),
    SettingDef(
        "PREDICTION_WINDOW_HOURS", "early_warning", "Look-ahead", "h", "int",
        _agent("PREDICTION_WINDOW_HOURS"),
        "How far ahead an alert can be.",
        minimum=12, maximum=168, step=6,
    ),
    SettingDef(
        "HAZE_AQI_TRIGGER", "early_warning", "Haze starts at", "AQI", "choice",
        _const(101),
        "Forecast air quality that flags haze.",
        options=((101, "101 · Sensitive groups"), (151, "151 · Unhealthy"), (201, "201 · Very unhealthy")),
    ),
    SettingDef(
        "PREDICTION_SCAN_INTERVAL_MINUTES", "early_warning", "Auto-scan every", "min", "int",
        _app("PREDICTION_SCAN_INTERVAL_MINUTES"),
        "0 turns the automatic scan off.",
        minimum=0, maximum=1440, step=15,
    ),
    SettingDef(
        "PUSH_PREDICTION_MIN_SCORE", "early_warning", "Push to phones at", "/ 100", "choice",
        _const(80),
        "AI warnings this strong are sent to citizens in the district.",
        options=((0, "Off"), (70, "70 · More warnings"), (80, "80 · Balanced"), (90, "90 · Only the strongest")),
    ),
    # --- B. What counts as dangerous ----------------------------------------------
    SettingDef(
        "RAINFALL_HEAVY_MM_24H", "hazard", "Heavy rain", "mm / 24 h", "float",
        _agent("RAINFALL_HEAVY_MM_24H"),
        "Used where a district has no local climate history (MET standard: 60 mm).",
        minimum=20, maximum=200, step=5,
    ),
    SettingDef(
        "WIND_SEVERE_KMH", "hazard", "Damaging gust", "km/h", "float",
        _agent("WIND_SEVERE_KMH"),
        "Gusts at or above this are damaging.",
        minimum=30, maximum=150, step=5,
    ),
    # --- C. Workflow timing ------------------------------------------------------
    SettingDef(
        "STALE_ASSESSMENT_HOURS", "workflow", "Assessment expires after", "h", "int",
        _const(6),
        "Then it is marked for re-assessment.",
        minimum=1, maximum=72,
    ),
    SettingDef(
        "DUP_WINDOW_HOURS", "workflow", "Duplicate window", "h", "int",
        _const(6),
        "Same hazard within 500 m is flagged.",
        minimum=1, maximum=48,
    ),
    SettingDef(
        "STALE_INVENTORY_DAYS", "workflow", "Stock record stale after", "days", "int",
        _const(30),
        "Then the depot should confirm it.",
        minimum=1, maximum=365,
    ),
)
_BY_KEY = {d.key: d for d in REGISTRY}

_lock = threading.Lock()
_cache: dict[str, Any] = {"at": 0.0, "rows": {}}


def _load_rows() -> dict[str, dict[str, Any]]:
    """All override rows keyed by setting key (raises on DB failure)."""
    rows = require_supabase().table(TABLE).select("key, value, updated_by, updated_at").execute().data or []
    return {str(r["key"]): r for r in rows}


def _rows() -> dict[str, dict[str, Any]]:
    now = time.monotonic()
    with _lock:
        if now - _cache["at"] < CACHE_SECONDS:
            return cast(dict[str, dict[str, Any]], _cache["rows"])
    try:
        rows = _load_rows()
    except Exception as exc:  # noqa: BLE001 — keep last good values / defaults
        logger.warning("system settings unavailable, using last known values: %s", exc)
        rows = cast(dict[str, dict[str, Any]], _cache["rows"])
    with _lock:
        _cache.update(at=now, rows=rows)
    return rows


def clear_cache() -> None:
    with _lock:
        _cache.update(at=0.0, rows={})


def _coerce(d: SettingDef, raw: Any) -> Any:
    """Validated value or raise ValueError."""
    if isinstance(raw, bool) or raw is None:
        raise ValueError("a number is required")
    if d.kind == "choice":
        allowed = [o[0] for o in d.options]
        val = int(raw)
        if val not in allowed:
            raise ValueError(f"must be one of {allowed}")
        return val
    val = int(raw) if d.kind == "int" else float(raw)
    if d.kind == "int" and float(raw) != int(raw):
        raise ValueError("must be a whole number")
    if d.minimum is not None and val < d.minimum:
        raise ValueError(f"must be at least {d.minimum:g}")
    if d.maximum is not None and val > d.maximum:
        raise ValueError(f"must be at most {d.maximum:g}")
    return val


def setting(key: str) -> Any:
    """Current value of a setting: a valid override, else the code default."""
    d = _BY_KEY[key]
    row = _rows().get(key)
    if row is not None:
        try:
            return _coerce(d, row.get("value"))
        except (TypeError, ValueError):
            logger.warning("ignoring invalid stored value for %s: %r", key, row.get("value"))
    return d.default()


def haze_pm25_threshold() -> float:
    return HAZE_AQI_TO_PM25.get(int(setting("HAZE_AQI_TRIGGER")), 35.5)


# ---------------------------------------------------------------------------
# Admin API
# ---------------------------------------------------------------------------
def _user_names(ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    try:
        rows = require_supabase().table("users").select("id, name").in_("id", list(ids)).execute().data or []
        return {str(r["id"]): r.get("name") for r in rows}
    except Exception:  # noqa: BLE001
        return {}


def list_settings() -> dict[str, Any]:
    try:
        rows = _load_rows()
        available = True
    except Exception as exc:  # noqa: BLE001
        logger.warning("system settings table unavailable: %s", exc)
        rows, available = dict[str, dict[str, Any]](), False
    names = _user_names({str(r["updated_by"]) for r in rows.values() if r.get("updated_by")})
    items = []
    for d in REGISTRY:
        row = rows.get(d.key)
        default = d.default()
        value = setting(d.key) if available else default
        items.append({
            "key": d.key, "group": d.group, "label": d.label, "unit": d.unit, "kind": d.kind,
            "value": value, "default": default, "is_default": row is None,
            "minimum": d.minimum, "maximum": d.maximum, "step": d.step,
            "options": [{"value": v, "label": lbl} for v, lbl in d.options],
            "help": d.help,
            "updated_at": row.get("updated_at") if row else None,
            "updated_by": names.get(str(row.get("updated_by"))) if row and row.get("updated_by") else None,
        })
    return {"items": items, "storage_available": available, "cache_seconds": CACHE_SECONDS}


def update_setting(key: str, value: Any, user: dict[str, Any]) -> dict[str, Any]:
    d = _BY_KEY.get(key)
    if d is None:
        raise HTTPException(status_code=404, detail=f"Unknown setting '{key}'")
    try:
        val = _coerce(d, value)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"{d.label}: {exc}") from exc
    try:
        require_supabase().table(TABLE).upsert({
            "key": key, "value": val, "updated_by": user.get("id"),
            "updated_at": get_myr_now_iso(),
        }, on_conflict="key").execute()
    except Exception as exc:  # noqa: BLE001
        logger.error("saving setting %s failed: %s", key, exc)
        raise HTTPException(status_code=503, detail="Settings could not be saved (is the system_settings migration applied?).") from exc
    clear_cache()
    return next(i for i in list_settings()["items"] if i["key"] == key)


def reset_setting(key: str, user: dict[str, Any]) -> dict[str, Any]:
    d = _BY_KEY.get(key)
    if d is None:
        raise HTTPException(status_code=404, detail=f"Unknown setting '{key}'")
    try:
        require_supabase().table(TABLE).delete().eq("key", key).execute()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="Settings could not be reset.") from exc
    clear_cache()
    return next(i for i in list_settings()["items"] if i["key"] == key)


__all__ = [
    "REGISTRY", "setting", "haze_pm25_threshold", "list_settings", "update_setting",
    "reset_setting", "clear_cache",
]
