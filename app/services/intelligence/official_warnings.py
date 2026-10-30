"""Official MET Malaysia warnings (via data.gov.my) as corroboration for predictions.

``GET https://api.data.gov.my/weather/warning`` lists the warnings in force now
(no history). Land warnings name their areas as ``State (District, District and
District)`` separated by bullets; Sarawak and Sabah are listed by division, e.g.
``Sarawak: Sibu (Selangau and Kanowit)`` or ``Sabah: Interior``.

A warning only adds context to a prediction (shown next to it); it never changes
the score, and a prediction is never created from a warning alone. Area names
that cannot be matched to a canonical district are skipped, never guessed. When
the feed is unreachable the result is ``None`` ("unknown"), not "no warnings".
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from typing import Any

import httpx

from app.core.logger import logger

URL = "https://api.data.gov.my/weather/warning"
SOURCE = "MET Malaysia (data.gov.my)"
CACHE_SECONDS = 15 * 60
TIMEOUT_SECONDS = 15.0

# Which prediction families a warning supports, by words in its English title.
_RELEVANCE = (
    ("thunderstorm", {"flood", "flash_flood", "landslide", "storm"}),
    ("heavy rain", {"flood", "flash_flood", "landslide"}),
    ("continuous rain", {"flood", "flash_flood", "landslide"}),
    ("tropical cyclone", {"storm", "flood"}),
    ("strong wind", {"storm"}),
)

# Sabah warnings name divisions; the canonical areas are its districts.
SABAH_DIVISIONS = {
    "west coast": ("Kota Belud", "Kota Kinabalu", "Papar", "Penampang", "Putatan", "Ranau", "Tuaran"),
    "interior": ("Beaufort", "Keningau", "Pensiangan", "Sipitang", "Tambunan", "Tenom"),
    "kudat": ("Kudat", "Kota Marudu", "Pitas"),
    "sandakan": ("Sandakan", "Kinabatangan", "Labuk Sagut", "Telupid"),
    "tawau": ("Tawau", "Kunak", "Lahad Datu", "Semporna"),
}

_lock = threading.Lock()
_cache: dict[str, Any] = {"at": 0.0, "data": None}


def _norm(value: Any) -> str:
    """Comparable name: "Larut & Matang" == "Larut Matang", "W.P. Labuan" == "Labuan"."""
    text = re.sub(r"&|\bdan\b", " ", str(value or "").lower().replace(".", " "))
    text = " ".join(text.split())
    for prefix in ("wilayah persekutuan ", "w p ", "wp "):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text


def _names(inner: str) -> list[str]:
    """'Kuala Muda, Kulim and Sik' -> ['Kuala Muda', 'Kulim', 'Sik']."""
    return [n.strip() for n in re.split(r",|\band\b|&", inner) if n.strip()]


def parse_areas(text: str, districts_by_state: dict[str, set[str]]) -> set[tuple[str, str | None]]:
    """Areas named in a land warning as {(state_key, district_key | None for the whole state)}.

    ``districts_by_state`` maps a normalised state to its normalised district names.
    """
    body = text.split(" until ")[0]
    if "over the states of" in body:
        body = body.split("over the states of", 1)[1]
    elif "over the state of" in body:
        body = body.split("over the state of", 1)[1]
    else:
        return set()  # waters / shipping only
    out: set[tuple[str, str | None]] = set()
    for segment in re.split(r"[•·�]|\s-\s", body):
        segment = segment.strip(" .;")
        if not segment:
            continue
        if ":" in segment:  # "Sarawak: Kuching, Sibu (Selangau and Kanowit)"
            state, rest = segment.split(":", 1)
            state_key = _norm(state)
            known = districts_by_state.get(state_key, set())
            for part in re.findall(r"([^,(]+?)\s*(?:\(([^)]*)\))?\s*(?:,|$)", rest):
                division, inner = _norm(part[0]), [_norm(n) for n in _names(part[1])]
                hits = [n for n in inner if n in known]
                if state_key == "sabah" and division in SABAH_DIVISIONS:
                    if hits:
                        out.update((state_key, h) for h in hits)
                    elif division in known:
                        out.add((state_key, division))  # e.g. "Tawau (Kalabakan)": Kalabakan lies in Tawau
                    else:
                        out.update((state_key, _norm(d)) for d in SABAH_DIVISIONS[division] if _norm(d) in known)
                elif hits:
                    out.update((state_key, h) for h in hits)
                elif division in known:
                    out.add((state_key, division))
            continue
        match = re.match(r"^(.*?)\s*\((.*)\)$", segment)
        if match:
            state_key = _norm(match.group(1))
            known = districts_by_state.get(state_key, set())
            out.update((state_key, n) for n in (_norm(x) for x in _names(match.group(2))) if n in known)
        elif _norm(segment) in districts_by_state:
            out.add((_norm(segment), None))  # whole state, e.g. "Melaka", "W.P. Kuala Lumpur"
    return out


def relevant_families(title: str) -> set[str]:
    t = title.lower()
    if "no advisory" in t:
        return set()
    fams: set[str] = set()
    for word, families in _RELEVANCE:
        if word in t:
            fams |= families
    return fams


def _fetch() -> list[dict[str, Any]] | None:
    now = time.monotonic()
    with _lock:
        if _cache["data"] is not None and now - _cache["at"] < CACHE_SECONDS:
            return list(_cache["data"])
    try:
        r = httpx.get(URL, timeout=TIMEOUT_SECONDS, follow_redirects=True)
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, list):
            raise ValueError("unexpected warning feed shape")
    except Exception as exc:  # noqa: BLE001 — context only
        logger.warning("official warnings unavailable: %s", exc)
        return None
    with _lock:
        _cache.update(at=now, data=data)
    return list(data)


def clear_cache() -> None:
    with _lock:
        _cache.update(at=0.0, data=None)


def _districts_by_state() -> dict[str, set[str]]:
    from app.services.geo import administrative_area_service as aas

    out: dict[str, set[str]] = {}
    for a in aas._cached_areas():
        out.setdefault(_norm(a.get("state")), set()).add(_norm(a.get("district")))
    return out


def active_warnings(now: datetime, warnings: list[dict[str, Any]] | None = None) -> list[dict[str, Any]] | None:
    """Land warnings in force (or starting later) at ``now``, with their areas parsed.
    None when the feed could not be read."""
    raw = warnings if warnings is not None else _fetch()
    if raw is None:
        return None
    districts = _districts_by_state()
    out = []
    for w in raw:
        issue = w.get("warning_issue") or {}
        title = str(issue.get("title_en") or "")
        families = relevant_families(title)
        valid_to = w.get("valid_to")
        if not families or not valid_to:
            continue
        try:
            if datetime.fromisoformat(str(valid_to)) < now.replace(tzinfo=None):
                continue
        except ValueError:
            continue
        areas = parse_areas(str(w.get("text_en") or ""), districts)
        if areas:
            out.append({"title": title, "issued": issue.get("issued"), "valid_from": w.get("valid_from"),
                        "valid_to": valid_to, "families": families, "areas": areas})
    return out


def attach(rows: list[dict[str, Any]], now: datetime, warnings: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Add ``official_warnings`` to each prediction: the warnings in force that cover its
    hazard and one of its districts (or its whole state). None when the feed is down."""
    from app.services.intelligence.hazard_evidence import hazard_family

    if not rows:
        return rows
    active = active_warnings(now, warnings)
    for row in rows:
        if active is None:
            row["official_warnings"] = None
            continue
        family = hazard_family(row.get("hazard_type"))
        state = _norm(row.get("state"))
        signals = row.get("signals") or {}
        # The prediction's own spelling of each district, keyed by its comparable form.
        districts = {_norm(d): str(d) for d in (signals.get("districts_affected") or [row.get("district")]) if d}
        matched = []
        for w in active:
            if family not in w["families"]:
                continue
            covered = sorted(districts[d] for s, d in w["areas"] if s == state and d in districts)
            whole_state = (state, None) in w["areas"]
            if covered or whole_state:
                matched.append({"title": w["title"], "issued": w["issued"], "valid_from": w["valid_from"],
                                "valid_to": w["valid_to"], "source": SOURCE,
                                "districts": covered or None,
                                "scope": "district" if covered else "state"})
        row["official_warnings"] = matched
    return rows


__all__ = ["active_warnings", "attach", "clear_cache", "parse_areas", "relevant_families", "SOURCE"]
