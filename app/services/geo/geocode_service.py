"""Canonical location resolution for the incident location picker.

Source of truth for state/district is ``administrative_areas`` (DOSM +
PLANMalaysia). Nominatim (OpenStreetMap) is used only for what the canonical
table cannot provide: postcode ↔ coordinate lookups and a street label.

Zone
====
There is no separate "zone" dataset in this system. ``zone`` is defined as the
PLANMalaysia district code (``administrative_areas.district_code``, a.k.a.
*kod daerah*) of the resolved canonical district. It is returned as ``None``
when the district is unresolved — it is never inferred from a postcode.

Every response carries ``status`` (``resolved`` | ``partial`` | ``ambiguous`` |
``unresolved`` | ``unavailable``) and per-field sources so the UI can show an
unresolved-location indicator instead of silently substituting a default.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any

import httpx

from app.core.config import settings
from app.core.logger import logger
from app.services.geo import administrative_area_service as aas

_NOMINATIM = "https://nominatim.openstreetmap.org"
_TIMEOUT = 8.0
_MALAYSIA_BBOX = (0.8, 99.6, 7.5, 119.3)  # (min_lat, min_lng, max_lat, max_lng)
_CACHE: dict[str, tuple[float, Any]] = {}
_CACHE_TTL = 24 * 3600.0
_last_call = 0.0
_LOCK = threading.Lock()


def _ua() -> str:
    return f"{getattr(settings, 'PROJECT_NAME', 'Vanguard')} (NADMA EOC console; geocoding via backend)"


def _nominatim(path: str, params: dict[str, Any]) -> Any | None:
    """Cached, rate-limited (≤1 req/s per Nominatim policy) GET. None on failure."""
    global _last_call
    key = path + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < _CACHE_TTL:
        return hit[1]
    with _LOCK:
        wait = 1.0 - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
    try:
        r = httpx.get(
            f"{_NOMINATIM}/{path}",
            params={**params, "format": "jsonv2"},
            headers={"User-Agent": _ua(), "Accept-Language": "en"},
            timeout=_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Nominatim %s failed: %s", path, exc)
        return None
    _CACHE[key] = (time.time(), data)
    return data


def in_malaysia(lat: float, lng: float) -> bool:
    a, b, c, d = _MALAYSIA_BBOX
    return a <= lat <= c and b <= lng <= d


def _area_payload(area: dict[str, Any] | None) -> dict[str, Any]:
    if not area:
        return {"administrative_area_id": None, "state": None, "district": None, "zone": None}
    return {
        "administrative_area_id": str(area.get("id")) if area.get("id") else None,
        "state": area.get("state"),
        "district": area.get("district"),
        "zone": area.get("district_code"),
    }


def reverse(lat: float, lng: float) -> dict[str, Any]:
    """Pin → canonical state/district/zone (+ postcode/street from Nominatim)."""
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or not in_malaysia(lat, lng):
        return {"status": "unresolved", "lat": lat, "lng": lng, **_area_payload(None),
                "postcode": None, "street": None, "sources": {},
                "message": "The pin is outside Malaysia."}
    area, method = aas.resolve_area_strict(lat, lng)
    osm = _nominatim("reverse", {"lat": lat, "lon": lng, "zoom": 18, "addressdetails": 1})
    addr = (osm or {}).get("address") or {}
    display_name = (osm or {}).get("display_name")
    postcode = re.sub(r"\D", "", str(addr.get("postcode") or ""))[:5] or None
    street = addr.get("road") or addr.get("neighbourhood") or addr.get("suburb") or addr.get("village")
    # Town people actually use (Mentakab, Kuala Krai…); the console offers it as the
    # incident's district text while administrative_area_id keeps the canonical one.
    locality = (
        addr.get("town") or addr.get("city") or addr.get("village") or addr.get("suburb")
        or addr.get("municipality") or addr.get("hamlet")
    )
    if method == "unavailable":
        status = "unavailable"
    elif area is None:
        status = "unresolved"
    elif method == "polygon" and postcode:
        status = "resolved"
    else:
        status = "partial"
    return {
        "status": status,
        "lat": lat,
        "lng": lng,
        **_area_payload(area),
        "postcode": postcode if postcode and len(postcode) == 5 else None,
        "street": street,
        "locality": locality,
        "display_name": display_name,
        "sources": {
            "district": f"administrative_areas ({method})" if area else None,
            "postcode": "OpenStreetMap Nominatim" if postcode else None,
        },
        "message": None if status == "resolved" else (
            "Administrative data is unavailable." if status == "unavailable"
            else "No canonical district contains this point." if area is None
            else "District matched by nearest centroid (no boundary match)." if method == "nearest_centroid"
            else "Postcode could not be determined for this point."
        ),
    }


def forward(state: str | None, district: str | None, postcode: str | None) -> dict[str, Any]:
    """Selection → coordinate. District centroid (canonical) or postcode lookup."""
    pc = re.sub(r"\D", "", postcode or "")[:5] or None
    area = aas.find_area(state, district) if district else None

    if pc and len(pc) == 5:
        results = _nominatim(
            "search",
            {"postalcode": pc, "countrycodes": "my", "addressdetails": 1, "limit": 5},
        )
        hits = []
        for r in results or []:
            try:
                lat, lng = float(r["lat"]), float(r["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if not in_malaysia(lat, lng):
                continue
            hit_area, method = aas.resolve_area_strict(lat, lng)
            hits.append((lat, lng, hit_area, method))
        if hits:
            # Keep hits consistent with the officer's district selection if any.
            if area:
                matching = [h for h in hits if h[2] and str(h[2].get("id")) == str(area.get("id"))]
            else:
                matching = hits
            districts = {str(h[2].get("id")) for h in hits if h[2]}
            if matching:
                lat, lng, hit_area, method = matching[0]
                ambiguous = len(districts) > 1 and not area
                return {
                    "status": "ambiguous" if ambiguous else ("resolved" if hit_area else "partial"),
                    "lat": lat, "lng": lng, **_area_payload(hit_area), "postcode": pc,
                    "candidates": [
                        {**_area_payload(h[2]), "lat": h[0], "lng": h[1]} for h in hits if h[2]
                    ] if ambiguous else [],
                    "sources": {"coordinate": "OpenStreetMap Nominatim (postcode)", "district": f"administrative_areas ({method})"},
                    "message": "Postcode spans more than one district; confirm the district." if ambiguous else None,
                }
            return {
                "status": "ambiguous", "lat": None, "lng": None, **_area_payload(area), "postcode": pc,
                "candidates": [{**_area_payload(h[2]), "lat": h[0], "lng": h[1]} for h in hits if h[2]],
                "sources": {},
                "message": "Postcode does not lie in the selected district.",
            }
        if results is None and not area:
            return {"status": "unavailable", "lat": None, "lng": None, **_area_payload(None),
                    "postcode": pc, "candidates": [], "sources": {},
                    "message": "Postcode lookup service is unavailable."}

    if area and area.get("centroid_lat") is not None and area.get("centroid_lng") is not None:
        return {
            "status": "resolved" if not pc else "partial",
            "lat": float(area["centroid_lat"]), "lng": float(area["centroid_lng"]),
            **_area_payload(area), "postcode": None, "candidates": [],
            "sources": {"coordinate": "administrative_areas centroid"},
            "message": None if not pc else "Postcode not found; pin placed at district centre.",
        }
    return {
        "status": "unresolved", "lat": None, "lng": None, **_area_payload(area), "postcode": pc,
        "candidates": [], "sources": {},
        "message": "Location could not be resolved; adjust the pin manually.",
    }


__all__ = ["reverse", "forward", "in_malaysia"]


# How useful each kind of place is as a map destination (higher first).
_TYPE_RANK = {
    "district": 100, "state": 98, "city": 95, "town": 92, "county": 88, "municipality": 88,
    "suburb": 80, "village": 78, "quarter": 74, "neighbourhood": 72, "hamlet": 70, "locality": 68,
    "island": 66, "river": 60, "station": 58, "hospital": 56, "school": 50, "road": 40,
}
_TYPE_LABEL = {
    "district": "District", "state": "State", "city": "City", "town": "Town", "county": "District",
    "municipality": "Municipality", "suburb": "Area", "village": "Village", "quarter": "Area",
    "neighbourhood": "Neighbourhood", "hamlet": "Village", "locality": "Locality", "island": "Island",
    "river": "River", "station": "Station", "hospital": "Hospital", "school": "School", "road": "Road",
}
# Below an exact district or state name, above anything OpenStreetMap would add.
_GOOGLE_RANK = 85
_area_index: dict[str, Any] = {"rows": [], "at": 0.0}


def _area_rows() -> list[dict[str, Any]]:
    """District/state names with centroids (small, cached 1 h) for instant local matches."""
    cached: list[dict[str, Any]] = _area_index["rows"]
    if cached and time.time() - _area_index["at"] < 3600:
        return cached
    try:
        from app.services.base import require_supabase

        rows = (
            require_supabase().table("administrative_areas")
            .select("id, state, district, centroid_lat, centroid_lng").execute().data or []
        )
        _area_index["rows"], _area_index["at"] = rows, time.time()
    except Exception as exc:  # noqa: BLE001
        logger.warning("administrative area index unavailable: %s", exc)
    rows: list[dict[str, Any]] = _area_index["rows"]
    return rows


def _match_strength(name: str, q: str) -> int:
    n, qq = name.lower(), q.lower()
    if n == qq:
        return 40
    if n.startswith(qq):
        return 25
    if all(t in n for t in qq.split()):
        return 12
    return 0


def _relevant(name: str, address: str, q: str) -> bool:
    """A result is relevant when the query's words appear in it, or its name is a close spelling."""
    from difflib import SequenceMatcher

    text = f"{name} {address}".lower()
    words = [w for w in q.lower().split() if len(w) >= 3]
    if words and all(w in text for w in words):
        return True
    n = name.lower()
    best = max((SequenceMatcher(None, w, part).ratio() for w in words or [q.lower()] for part in n.split() or [n]), default=0)
    return SequenceMatcher(None, q.lower(), n).ratio() >= 0.75 or (len(words) == 1 and best >= 0.8)


def _local_areas(q: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    states_seen: set[str] = set()
    for r in _area_rows():
        lat, lng = r.get("centroid_lat"), r.get("centroid_lng")
        if lat is None or lng is None:
            continue
        d, st = str(r.get("district") or ""), str(r.get("state") or "")
        m = _match_strength(d, q)
        if m:
            out.append({"id": f"area-{r.get('id')}", "name": d, "address": st, "display_name": f"{d}, {st}",
                        "type": "district", "lat": float(lat), "lng": float(lng), "_score": _TYPE_RANK["district"] + m})
        ms = _match_strength(st, q)
        if ms and st not in states_seen:
            states_seen.add(st)
            # State centre = mean of its district centroids.
            pts = [(float(x["centroid_lat"]), float(x["centroid_lng"])) for x in _area_rows()
                   if x.get("state") == st and x.get("centroid_lat") is not None]
            if pts:
                out.append({"id": f"state-{st}", "name": st, "address": "Malaysia", "display_name": f"{st}, Malaysia",
                            "type": "state", "lat": sum(p[0] for p in pts) / len(pts), "lng": sum(p[1] for p in pts) / len(pts),
                            "_score": _TYPE_RANK["state"] + ms})
    return out


def search_places(query: str, limit: int = 6, use_google: bool = False) -> list[dict[str, Any]]:
    """Free-text place search inside Malaysia, ranked so useful destinations come first.

    1. Malaysia's own district and state list (instant, exact names).
    2. With ``use_google``, Google Places (businesses and facilities by name or type).
    3. Photon (OpenStreetMap, typo-tolerant), then Nominatim, when Google gave nothing.
    Results are ranked by place kind (district/town before roads and buildings)
    and by how well the name matches, and duplicates are merged. Everything goes
    through the backend (no browser CORS block) and is cached."""
    q = " ".join((query or "").split())[:100]
    if len(q) < 2:
        return []
    limit = max(1, min(limit, 10))
    results = _local_areas(q)
    google: list[dict[str, Any]] = []
    if use_google:
        from agent.tools import gis

        google = gis.search_text(q, 10)
    for r in google:
        lat, lng = float(r["lat"]), float(r["lng"])
        if in_malaysia(lat, lng):
            results.append({**r, "_score": _GOOGLE_RANK + _match_strength(str(r.get("name") or ""), q)})
    osm: list[dict[str, Any]] = []
    if not google:
        osm = _photon_search(q, 10)
        if not osm:
            osm = _nominatim_search(q, 10)
    for r in osm:
        name = str(r.get("name") or "")
        # Keep typo matches ("kelntan" -> Kelantan) but drop loose ones ("flood" -> "Food Avenue").
        if not _relevant(name, str(r.get("address") or ""), q):
            continue
        kind = str(r.get("type") or "")
        r["_score"] = _TYPE_RANK.get(kind, 45) + _match_strength(name, q)
        results.append(r)
    # Merge duplicates: same name within ~3 km, keeping the better-ranked one.
    results.sort(key=lambda r: r["_score"], reverse=True)
    kept: list[dict[str, Any]] = []
    for r in results:
        # Areas (district/state/city) of the same name are one destination even ~30 km apart.
        def near(k: dict[str, Any]) -> float:
            wide = {"district", "state", "city", "town", "county"}
            return 0.3 if (k.get("type") in wide or r.get("type") in wide) else 0.03
        if any(str(k["name"]).lower() == str(r["name"]).lower() and abs(k["lat"] - r["lat"]) < near(k) and abs(k["lng"] - r["lng"]) < near(k) for k in kept):
            continue
        kept.append(r)
    for r in kept:
        r["kind_label"] = r.get("kind_label") or _TYPE_LABEL.get(str(r.get("type") or ""), "Place")
        r.pop("_score", None)
    return kept[:limit]


def _nominatim_search(q: str, limit: int) -> list[dict[str, Any]]:
    rows = _nominatim("search", {"q": q, "countrycodes": "my", "limit": limit, "addressdetails": 0}) or []
    out: list[dict[str, Any]] = []
    for r in rows if isinstance(rows, list) else []:
        try:
            lat, lng = float(r.get("lat")), float(r.get("lon"))
        except (TypeError, ValueError):
            continue
        if not in_malaysia(lat, lng):
            continue
        name = str(r.get("display_name") or "")
        head, _, rest = name.partition(", ")
        out.append({
            "id": str(r.get("place_id") or f"{lat},{lng}"),
            "name": r.get("name") or head,
            "address": rest,
            "display_name": name,
            "type": r.get("type") or r.get("category"),
            "lat": lat,
            "lng": lng,
        })
    return out


_PHOTON = "https://photon.komoot.io/api/"


def _photon_search(q: str, limit: int) -> list[dict[str, Any]]:
    """Fallback place search (Photon, OpenStreetMap data, no key), limited to Malaysia."""
    key = f"photon?{q}&{limit}"
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < _CACHE_TTL:
        cached: list[dict[str, Any]] = hit[1]
        return cached
    a, b, c, d = _MALAYSIA_BBOX
    try:
        r = httpx.get(
            _PHOTON,
            params={"q": q, "limit": max(1, min(limit, 10)), "bbox": f"{b},{a},{d},{c}", "lang": "en"},
            headers={"User-Agent": _ua()},
            timeout=_TIMEOUT,
        )
        r.raise_for_status()
        features = r.json().get("features") or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("Photon search failed: %s", exc)
        return []
    out: list[dict[str, Any]] = []
    for f in features:
        props = f.get("properties") or {}
        coords = (f.get("geometry") or {}).get("coordinates") or []
        if len(coords) < 2 or str(props.get("countrycode", "")).upper() != "MY":
            continue
        lng, lat = float(coords[0]), float(coords[1])
        if not in_malaysia(lat, lng):
            continue
        name = props.get("name") or props.get("street") or props.get("city") or "Unnamed place"
        address = ", ".join(str(x) for x in (props.get("street"), props.get("city"), props.get("county"), props.get("state"), props.get("postcode")) if x and x != name)
        out.append({
            "id": f"{props.get('osm_type', '')}{props.get('osm_id', '')}" or f"{lat},{lng}",
            "name": name,
            "address": address,
            "display_name": ", ".join(x for x in (name, address) if x),
            "type": "road" if props.get("osm_key") == "highway" else props.get("osm_value"),
            "lat": lat,
            "lng": lng,
        })
    _CACHE[key] = (time.time(), out)
    return out
