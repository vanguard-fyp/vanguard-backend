"""Open relief centres (PPS) from JKM InfoBencana: where people are evacuated now.

``GET /api/pusat-buka.php?a=0&b=1`` lists every open centre nationwide with its
state, district, victims, families and % of capacity (an empty list when none
are open). It is the feed behind JKM's public dashboard, not a published API,
so an unexpected shape is treated as unavailable, never as "no centres".

Like the MET warnings this only adds context: it never changes a hazard score,
never creates an incident and never overwrites a reported figure. JKM counts
only people who reached a centre, so no centres open does not mean no danger.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx

from app.core.logger import logger
from app.services.intelligence.official_warnings import _norm

URL = "https://infobencanajkmv2.jkm.gov.my/api/pusat-buka.php"
SOURCE = "JKM InfoBencana"
CACHE_SECONDS = 20 * 60
FAILED_RETRY_SECONDS = 2 * 60
TIMEOUT_SECONDS = 20.0
NEARLY_FULL_PCT = 90

_lock = threading.Lock()
_cache: dict[str, Any] = {"at": 0.0, "data": None, "ttl": CACHE_SECONDS}


def clear_cache() -> None:
    with _lock:
        _cache.update(at=0.0, data=None, ttl=CACHE_SECONDS)


def _int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _coord(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_points(payload: Any) -> list[dict[str, Any]]:
    """Centres from the feed's JSON. Raises ValueError when the shape is not recognised."""
    if payload == []:  # how the feed says "none open"
        return []
    points = payload.get("points") if isinstance(payload, dict) else None
    if not isinstance(points, list):
        raise ValueError("no 'points' list")
    out: list[dict[str, Any]] = []
    for p in points:
        if not isinstance(p, dict) or not p.get("name") or not p.get("negeri") or not p.get("daerah"):
            raise ValueError("centre without name, state or district")
        out.append({
            "id": str(p.get("id")),
            "name": str(p["name"]).replace("\\'", "'").strip(),
            "state": str(p["negeri"]).strip(),
            "district": str(p["daerah"]).strip(),
            "mukim": p.get("mukim"),
            "hazard": p.get("bencana"),
            "lat": _coord(p.get("latti")),
            "lng": _coord(p.get("longi")),
            "victims": _int(p.get("mangsa")),
            "families": _int(p.get("keluarga")),
            "capacity_pct": _int(p.get("kapasiti")),
        })
    return out


def _fetch() -> list[dict[str, Any]] | None:
    try:
        resp = httpx.get(URL, params={"a": 0, "b": 1}, timeout=TIMEOUT_SECONDS, follow_redirects=True,
                         headers={"User-Agent": "Vanguard-EOC/1.0 (disaster early warning; FYP)"})
        resp.raise_for_status()
        return parse_points(resp.json())
    except ValueError as exc:
        logger.error("JKM relief centre feed format changed: %s; treated as unavailable", exc)
    except Exception as exc:  # noqa: BLE001 — reported as unavailable
        logger.warning("JKM relief centre feed unavailable: %s", exc)
    return None


def _place(found: list[dict[str, Any]]) -> None:
    """JKM sometimes names a city, not a district ("Shah Alam"). Those centres get the
    administrative district their coordinates fall in; if none, they are left out of
    matching and logged, never guessed."""
    from app.services.geo import administrative_area_service as aas

    try:
        known = {(_norm(a.get("state")), _norm(a.get("district"))) for a in aas._cached_areas()}
    except Exception:  # noqa: BLE001 — names are still matched as published
        return
    for c in found:
        if not known or (_norm(c["state"]), _norm(c["district"])) in known:
            continue
        area = aas.resolve_area_for_point(c["lat"], c["lng"]) if c["lat"] is not None and c["lng"] is not None else None
        if area and _norm(area.get("state")) == _norm(c["state"]):
            c["admin_district"] = area.get("district")
        else:
            logger.warning("JKM district not matched to an administrative area: %s, %s", c["district"], c["state"])


_refreshing = False


def centres_nowait() -> list[dict[str, Any]] | None:
    """Like centres(), but never waits on the JKM site (it can take ~20 s).

    Returns the last good list, even past its cache time, and refreshes it in
    the background when due. None (unknown) until the first fetch lands."""
    global _refreshing
    now = time.monotonic()
    with _lock:
        data: list[dict[str, Any]] | None = _cache["data"]
        due = not _cache["at"] or now - _cache["at"] >= _cache["ttl"]
        start = due and not _refreshing
        if start:
            _refreshing = True
    if start:
        def run() -> None:
            global _refreshing
            try:
                centres()
            finally:
                with _lock:
                    _refreshing = False

        threading.Thread(target=run, name="jkm-relief-refresh", daemon=True).start()
    return data


def centres() -> list[dict[str, Any]] | None:
    """Every open centre, or None when the feed could not be read ("unknown")."""
    now = time.monotonic()
    with _lock:
        if _cache["at"] and now - _cache["at"] < _cache["ttl"]:
            cached: list[dict[str, Any]] | None = _cache["data"]
            return cached
    data = _fetch()
    if data:
        _place(data)
    with _lock:
        _cache.update(at=now, data=data, ttl=CACHE_SECONDS if data is not None else FAILED_RETRY_SECONDS)
    return data


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "open": len(rows),
        "victims": sum(c["victims"] for c in rows),
        "families": sum(c["families"] for c in rows),
        "nearly_full": sum(1 for c in rows if c["capacity_pct"] >= NEARLY_FULL_PCT),
        "source": SOURCE,
    }


def _district_of(c: dict[str, Any]) -> str:
    return str(c.get("admin_district") or c["district"])


def for_area(found: list[dict[str, Any]], state: Any, districts: list[Any] | None = None) -> list[dict[str, Any]]:
    """Centres in a state, optionally only in the named districts."""
    wanted = {_norm(d) for d in (districts or []) if d}
    key = _norm(state)
    return [c for c in found if _norm(c["state"]) == key and (not wanted or {_norm(c["district"]), _norm(_district_of(c))} & wanted)]


def by_district(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per district (state, district, open, victims, ...), most victims first."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for c in found:
        groups.setdefault((_norm(c["state"]), _norm(_district_of(c))), []).append(c)
    rows = [{"state": g[0]["state"], "district": _district_of(g[0]),
             "jkm_names": sorted({c["district"] for c in g}), **summarise(g)} for g in groups.values()]
    return sorted(rows, key=lambda r: -r["victims"])


def attach(rows: list[dict[str, Any]], found: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Add ``relief_centres`` to each prediction: JKM's open centres in its districts.
    None when the feed is down; ``open`` is 0 when it was read and has none there."""
    if not rows:
        return rows
    data = found if found is not None else centres()
    for row in rows:
        if data is None:
            row["relief_centres"] = None
            continue
        signals = row.get("signals") or {}
        names = signals.get("districts_affected") or ([row["district"]] if row.get("district") else None)
        row["relief_centres"] = summarise(for_area(data, row.get("state"), names))
    return rows


def uncovered_districts(found: list[dict[str, Any]], incidents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Districts with people in JKM centres but no active incident recorded here."""
    covered = {
        (_norm(i.get("state")), _norm(d))
        for i in incidents for d in (i.get("district"), i.get("administrative_district")) if d
    }
    return [r for r in by_district(found)
            if r["victims"] > 0
            and not {(_norm(r["state"]), _norm(n)) for n in [r["district"], *r["jkm_names"]]} & covered]


__all__ = ["attach", "by_district", "centres", "clear_cache", "for_area", "parse_points", "summarise",
           "uncovered_districts", "NEARLY_FULL_PCT", "SOURCE"]
