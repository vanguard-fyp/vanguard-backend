"""Report credibility check: is this incident report likely real? (advisory only)

Produces the ``credibility`` block of an incident assessment so officers can
triage citizen reports. It NEVER changes the incident's status; the verdict is
a suggestion for the reviewing officer.

Signals (each adds or removes points from a neutral 50):

* **Source** — an incident entered by an officer adds some points (a trained,
  accountable reporter), a sensor / telemetry reading adds more. A citizen's
  report, including one an officer only relayed, adds none.
* **Early warning** — a recent Vanguard warning for the same hazard and district.
  A forecast warning does not add to "Conditions" when those already support the
  report, because both come from the same weather data.
* **Corroboration** — other open reports of the same hazard within 5 km and
  48 h of this one.
* **Conditions** — whether measured/forecast conditions fit the claimed hazard
  (rain + river flow for floods, AQI for haze, gusts for storms, dryness for
  fires). Only used when the data was retrieved; absence is never a penalty.
* **Reporter history** — the reporter's earlier reports that officers verified
  or rejected.
* **Detail** — very short descriptions with no photo are weaker evidence.
* **Photos (AI vision)** — every attached photo (up to the app limit of 5) is checked by an image-capable model (Gemini, then the OpenRouter vision fallbacks): does the scene
  show the claimed hazard, and are there signs of editing, AI generation,
  screenshots or stock imagery? Skipped (and reported as such) when the images
  cannot be fetched or no vision model is available.

Verdict: score >= 65 "Likely genuine", <= 35 "Possibly false", otherwise
"Needs verification".
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from app.core.logger import logger

CREDIBILITY_VERSION = "credibility-v2"

_OFFICER_POINTS = 10
_EARLY_WARNING_POINTS = 15
_EARLY_WARNING_HOURS = 72

_CORROBORATION_KM = 5.0
_CORROBORATION_HOURS = 48
_MAX_IMAGES = 5  # same as the mobile reporter's attachment limit
_MAX_IMAGE_BYTES = 5 * 1024 * 1024
_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
_OFFICIAL_SOURCES = ("sensor", "jps", "metmalaysia", "radar", "apm", "bomba", "patrol", "nadma")
_CLOSED_STATUSES = {"rejected", "archived"}
# Automatic measurement feeds: these are data, not a person's claim.
_SENSOR_SOURCES = ("sensor", "telemetry", "radar", "gauge")

Verdict = Literal["Likely genuine", "Needs verification", "Possibly false"]


class _ImageCheck(BaseModel):
    shows_claimed_hazard: Literal["yes", "no", "unclear"]
    signs_of_manipulation_or_ai: bool
    looks_like_screenshot_or_stock: bool
    observation: str = Field(max_length=200, description="What the image shows, in one short sentence")


class _ImagesVerdict(BaseModel):
    images: list[_ImageCheck] = Field(default_factory=list)


# ─── helpers ────────────────────────────────────────────────────────────────

def _f(value: Any) -> float | None:
    try:
        if value is None or isinstance(value, bool):
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def _signal(key: str, label: str, points: int, detail: str) -> dict[str, Any]:
    effect = "supports" if points > 0 else ("weakens" if points < 0 else "neutral")
    return {"key": key, "label": label, "effect": effect, "points": points, "detail": detail}


# ─── signals ────────────────────────────────────────────────────────────────

def _source_signal(supabase: Any, incident: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Returns (signal, is_official)."""
    source = str(incident.get("source") or "").strip()
    role = None
    uid = incident.get("reported_by_user_id")
    if uid:
        try:
            rows = supabase.table("users").select("role").eq("id", str(uid)).limit(1).execute().data or []
            role = rows[0].get("role") if rows else None
        except Exception as exc:  # noqa: BLE001
            logger.debug("credibility: reporter role lookup failed: %s", exc)
    official_source = any(k in source.lower() for k in _OFFICIAL_SOURCES)
    officer = bool(role) and role != "Citizen Reporter"

    sensor = any(k in source.lower() for k in _SENSOR_SOURCES) and not uid
    if sensor:
        return _signal("source", "Sensor reading", 20, f"Raised by an automatic sensor / telemetry feed ({source})."), True
    if "citizen" in source.lower() and officer:
        return _signal("source", "Citizen report relayed by an officer", 0,
                       f"Entered by {role} on behalf of a member of the public."), True
    if officer or (official_source and role != "Citizen Reporter"):
        who = f"{role}" if officer else source
        return _signal("source", "Reported by an officer", _OFFICER_POINTS, f"Entered by {who}."), True
    return _signal("source", "Citizen report", 0, f"Submitted by a member of the public (source: {source or 'n/a'})."), False


def _early_warning_signal(
    supabase: Any, incident: dict[str, Any], family: str, conditions: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """A recent early warning for the same hazard and district (active, or promoted to this report)."""
    from app.services.intelligence.hazard_evidence import hazard_family
    from app.services.intelligence.official_warnings import _norm

    state = incident.get("state")
    names = {_norm(d) for d in (incident.get("district"), incident.get("administrative_district")) if d}
    if not state or not names:
        return None
    try:
        rows = (supabase.table("hazard_predictions")
                .select("hazard_type, state, district, signals, hazard_score, generated_at")
                .eq("state", state).in_("status", ["active", "promoted"]).execute()).data or []
    except Exception as exc:  # noqa: BLE001 — absence is never a penalty
        logger.debug("credibility: early warning lookup failed: %s", exc)
        return None
    now = _ts(incident.get("occurred_at")) or datetime.now(timezone.utc)
    rain = ("flood", "flash_flood")
    best: dict[str, Any] | None = None
    for p in rows:
        kind = hazard_family(p.get("hazard_type"))
        if kind != family and not (kind in rain and family in rain):
            continue
        made = _ts(p.get("generated_at"))
        if made is None or abs((now - made).total_seconds()) > _EARLY_WARNING_HOURS * 3600:
            continue
        signals = p.get("signals") or {}
        covered = {_norm(d) for d in (signals.get("districts_affected") or [p.get("district")]) if d}
        if covered & names and (best is None or (p.get("hazard_score") or 0) > (best.get("hazard_score") or 0)):
            best = p
    if best is None:
        return None
    observed = (best.get("signals") or {}).get("basis") == "observed"
    what = "JPS gauges measured" if observed else "Vanguard forecast"
    detail = f"{what} {best.get('hazard_type')} here (hazard score {best.get('hazard_score')}/100)."
    if not observed and conditions is not None and int(conditions["points"]) > 0:
        return _signal("early_warning", "Early warning for this area", 0,
                       detail + " Not added again: it uses the same weather data as the conditions check.")
    return _signal("early_warning", "Early warning for this area", _EARLY_WARNING_POINTS, detail)


def _corroboration_signal(supabase: Any, incident: dict[str, Any], family: str) -> dict[str, Any]:
    from app.services.intelligence.hazard_evidence import hazard_family

    lat, lng = _f(incident.get("lat")), _f(incident.get("lng"))
    when = _ts(incident.get("occurred_at") or incident.get("created_at")) or datetime.now(timezone.utc)
    if lat is None or lng is None:
        return _signal("corroboration", "Nearby reports", 0, "No coordinates, so nearby reports could not be checked.")
    try:
        rows = (
            supabase.table("incidents")
            .select("id, lat, lng, status, occurred_at, created_at, reported_by_user_id, disaster_types(name)")
            .gte("occurred_at", (when - timedelta(hours=_CORROBORATION_HOURS)).isoformat())
            .lte("occurred_at", (when + timedelta(hours=_CORROBORATION_HOURS)).isoformat())
            .execute()
            .data
            or []
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("credibility: corroboration query failed: %s", exc)
        return _signal("corroboration", "Nearby reports", 0, "Nearby reports could not be checked.")

    reporters: set[str] = set()
    for r in rows:
        if str(r.get("id")) == str(incident.get("id")):
            continue
        if str(r.get("status") or "").lower() in _CLOSED_STATUSES:
            continue
        rlat, rlng = _f(r.get("lat")), _f(r.get("lng"))
        if rlat is None or rlng is None or _km(lat, lng, rlat, rlng) > _CORROBORATION_KM:
            continue
        rtype = (r.get("disaster_types") or {}).get("name") if isinstance(r.get("disaster_types"), dict) else None
        if hazard_family(rtype) != family:
            continue
        # Several reports from the same person are not independent corroboration.
        reporter = str(r.get("reported_by_user_id") or r.get("id"))
        if reporter == str(incident.get("reported_by_user_id") or ""):
            continue
        reporters.add(reporter)
    independent = len(reporters)
    if independent:
        pts = min(25, 12 * independent)
        return _signal(
            "corroboration", "Nearby reports", pts,
            f"{independent} other independent report(s) of the same hazard within {_CORROBORATION_KM:g} km / {_CORROBORATION_HOURS} h.",
        )
    return _signal(
        "corroboration", "Nearby reports", 0,
        f"No other reports of this hazard within {_CORROBORATION_KM:g} km / {_CORROBORATION_HOURS} h (neutral: it may be the first).",
    )


def _conditions_signal(family: str, obs: dict[str, Any]) -> dict[str, Any] | None:
    rain = obs.get("rain_forecast") or {}
    river = obs.get("river_discharge") or {}
    surface = obs.get("surface_conditions") or {}
    aq = obs.get("air_quality") or {}

    if family in ("flood", "flash_flood", "landslide"):
        r24 = _f(rain.get("next_24h_mm"))
        heavy = _f(rain.get("heavy_rain_threshold_mm_24h")) or 50.0
        past7 = _f(surface.get("rain_past_7_days_mm"))
        today, median = _f(river.get("today_m3s")), _f(river.get("recent_median_m3s") or river.get("past_week_median_m3s"))
        elevated = today is not None and median is not None and median != 0 and today / median >= 1.5
        wet = (r24 is not None and r24 >= heavy * 0.5) or (past7 is not None and past7 >= 100)
        if elevated or wet:
            bits = []
            if elevated and today is not None and median:
                bits.append(f"river flow {today / median:.1f}x the past-week median")
            if r24 is not None:
                bits.append(f"{r24:.0f} mm rain forecast in 24 h")
            if past7 is not None:
                bits.append(f"{past7:.0f} mm rain in the past 7 days")
            return _signal("conditions", "Weather fits the report", 15, "Conditions support it: " + ", ".join(bits) + ".")
        dry = r24 is not None and r24 < 5 and (today is None or median is None or today <= median) and (past7 is None or past7 < 20)
        if dry:
            return _signal(
                "conditions", "Weather does not obviously fit", -10,
                f"Little rain ({r24:.0f} mm forecast in 24 h) and normal river flow. A burst pipe or drainage "
                "failure is still possible, so this is a weak signal.",
            )
        return _signal("conditions", "Weather inconclusive", 0, "Rain/river data neither clearly supports nor contradicts the report.")
    if family == "haze":
        aqi = _f(aq.get("aqi_now"))
        if aqi is None:
            return None
        if aqi >= 101:
            return _signal("conditions", "Air quality fits the report", 15, f"Modelled AQI {aqi:.0f} ({aq.get('aqi_now_category')}).")
        if aqi <= 50:
            return _signal("conditions", "Air quality does not fit", -10, f"Modelled AQI is good ({aqi:.0f}); local smoke is still possible.")
        return _signal("conditions", "Air quality inconclusive", 0, f"Modelled AQI {aqi:.0f}.")
    if family == "storm":
        gust = _f(surface.get("max_gust_24h_kmh"))
        if gust is None:
            return None
        if gust >= 50:
            return _signal("conditions", "Wind fits the report", 15, f"Gusts up to {gust:.0f} km/h forecast in 24 h.")
        return _signal("conditions", "Wind inconclusive", 0, f"Gusts up to {gust:.0f} km/h forecast (thunderstorm cells are often missed by models).")
    if family == "drought":
        past7 = _f(surface.get("rain_past_7_days_mm"))
        usual = _f(river.get("today_vs_recent_median"))
        if (usual is not None and usual <= 0.6) or (past7 is not None and past7 < 10):
            bits = ([f"river at {usual * 100:.0f}% of usual"] if usual is not None else []) + (
                [f"{past7:.0f} mm rain in 7 days"] if past7 is not None else [])
            return _signal("conditions", "Dry conditions fit the report", 15, "Conditions support it: " + ", ".join(bits) + ".")
        if past7 is not None and past7 >= 100:
            return _signal("conditions", "Recent rain does not fit", -10, f"{past7:.0f} mm rain fell in the past 7 days.")
        return _signal("conditions", "Conditions inconclusive", 0, "Rain and river flow neither clearly support nor contradict a drought.")
    if family == "earthquake":
        eq = obs.get("recent_earthquakes") or {}
        if not eq:
            return None
        if eq.get("count_7d"):
            return _signal("conditions", "Recorded tremors fit the report", 20,
                           f"USGS recorded {eq['count_7d']} earthquake(s) within {eq['radius_km']:.0f} km in 7 days "
                           f"(largest M{eq['largest_magnitude']:g}).")
        return _signal("conditions", "No recorded tremor nearby", -10,
                       f"USGS lists no M{eq['min_magnitude']:g}+ earthquake within {eq['radius_km']:.0f} km in 7 days; "
                       "small local tremors can be missed.")
    if family == "fire":
        fd = obs.get("satellite_fire_detections") or {}
        if fd.get("detections_last_24h"):
            return _signal("conditions", "Satellite sees fire nearby", 20,
                           f"NASA FIRMS: {fd['detections_last_24h']} detection(s) in 24 h, nearest {fd['nearest_km']} km.")
        rh = _f(surface.get("min_humidity_24h_pct"))
        if rh is None:
            return None
        if rh <= 50:
            return _signal("conditions", "Dry conditions fit the report", 10, f"Minimum humidity {rh:.0f}% in the next 24 h.")
        return _signal("conditions", "Conditions inconclusive", 0, f"Minimum humidity {rh:.0f}% (fires can start in humid weather too).")
    return None


def _history_signal(supabase: Any, incident: dict[str, Any], is_official: bool) -> dict[str, Any] | None:
    uid = incident.get("reported_by_user_id")
    if not uid or is_official:
        return None
    try:
        rows = (
            supabase.table("incidents")
            .select("id, status")
            .eq("reported_by_user_id", str(uid))
            .neq("id", str(incident.get("id")))
            .execute()
            .data
            or []
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("credibility: reporter history failed: %s", exc)
        return None
    statuses = [str(r.get("status") or "").lower() for r in rows]
    rejected = sum(1 for s in statuses if s == "rejected")
    confirmed = sum(1 for s in statuses if s in ("verified", "responding", "resolved"))
    if not statuses:
        return _signal("history", "First report from this reporter", 0, "No earlier reports to compare.")
    if rejected >= 2 and rejected > confirmed:
        return _signal("history", "Reporter history", -15, f"{rejected} of this reporter's {len(statuses)} earlier reports were rejected.")
    if confirmed >= 2 and rejected == 0:
        return _signal("history", "Reporter history", 10, f"{confirmed} earlier reports from this reporter were confirmed by officers.")
    return _signal("history", "Reporter history", 0, f"{confirmed} confirmed / {rejected} rejected earlier reports.")


def _detail_signal(incident: dict[str, Any], media_count: int) -> dict[str, Any] | None:
    desc = str(incident.get("description") or "").strip()
    if len(desc) < 20 and media_count == 0:
        return _signal("detail", "Very little detail", -10, "Short description and no photo or video attached.")
    if len(desc) >= 80 and media_count:
        return _signal("detail", "Detailed report", 5, "Detailed description with attached media.")
    return None


# ─── photos ─────────────────────────────────────────────────────────────────

def _fetch_images(supabase: Any, refs: list[str]) -> tuple[list[tuple[bytes, str]], int]:
    """Download up to ``_MAX_IMAGES`` images. Returns (images, unreachable_count)."""
    from app.services.incident.media_service import BUCKET, REF_PREFIX

    images: list[tuple[bytes, str]] = []
    unreachable = 0
    for ref in refs:
        if len(images) >= _MAX_IMAGES:
            break
        ref = ref or ""
        lower = ref.lower().split("?")[0]
        if lower.endswith((".mp4", ".mov", ".webm", ".m4v")):
            continue  # videos are not analysed
        try:
            if ref.startswith(REF_PREFIX):
                data = supabase.storage.from_(BUCKET).download(ref[len(REF_PREFIX):])
                mime = None
            elif ref.startswith(("http://", "https://")):
                resp = httpx.get(ref, timeout=10, follow_redirects=True)
                resp.raise_for_status()
                data = resp.content
                mime = (resp.headers.get("content-type") or "").split(";")[0].strip().lower() or None
            else:
                unreachable += 1  # e.g. a device-local path from a failed upload
                continue
        except Exception as exc:  # noqa: BLE001
            logger.warning("credibility: could not fetch media %s: %s", ref[:80], exc)
            unreachable += 1
            continue
        if not data or len(data) > _MAX_IMAGE_BYTES:
            unreachable += 1
            continue
        if mime not in _IMAGE_TYPES:
            mime = _sniff_image(data)
        if mime is None:
            continue
        images.append((data, mime))
    return images, unreachable


def _sniff_image(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1"):
        return "image/heic"
    return None


def _photo_signals(supabase: Any, incident: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    refs = [r for r in (incident.get("media_urls") or []) if r]
    vision: dict[str, Any] = {"status": "no_media", "images_checked": 0, "observations": [], "model": None}
    if not refs:
        return [], vision

    images, unreachable = _fetch_images(supabase, refs)
    if not images:
        vision["status"] = "media_unreachable"
        detail = "Attached media could not be downloaded for analysis" + (
            " (device-only file paths: the upload from the phone likely failed)." if unreachable else "."
        )
        return [_signal("photos", "Photos not analysed", 0, detail)], vision

    hazard = incident.get("type") or "the reported hazard"
    prompt = (
        "You are helping disaster-response officers in Malaysia triage a citizen report. "
        f"The report claims: {hazard} at {incident.get('location') or incident.get('district') or 'an unspecified place'}. "
        f"Description: {str(incident.get('description') or '')[:400]!r}.\n"
        f"For each of the {len(images)} attached image(s), in order, judge: does it actually show the claimed hazard "
        "(yes / no / unclear); are there signs it was edited or AI-generated (warped details, inconsistent lighting or "
        "text, impossible geometry); does it look like a screenshot, a news/stock photo, or a picture of a screen. "
        "Be conservative: only flag manipulation or stock imagery when the evidence is visible. Describe what you see "
        "in one short factual sentence."
    )
    try:
        from agent.models.llm import generate_structured_with_images, last_used_model

        result = generate_structured_with_images(prompt, images, _ImagesVerdict, timeout=40)
        checks = result.images[: len(images)]
        vision["model"] = last_used_model()
    except Exception as exc:  # noqa: BLE001 — vision is optional
        logger.warning("credibility: image analysis unavailable: %s", exc)
        vision["status"] = "vision_unavailable"
        return [_signal("photos", "Photos not analysed", 0, "AI image analysis is unavailable right now; please view the photos.")], vision

    vision["status"] = "assessed"
    vision["images_checked"] = len(checks)
    vision["observations"] = [c.observation for c in checks]
    signals: list[dict[str, Any]] = []
    shows = [c.shows_claimed_hazard for c in checks]
    if "yes" in shows:
        signals.append(_signal("photos", "Photo shows the hazard", 15, f"{shows.count('yes')} of {len(checks)} image(s) show the claimed {hazard}."))
    elif shows and all(s == "no" for s in shows):
        signals.append(_signal("photos", "Photo does not match", -20, f"None of the {len(checks)} image(s) show the claimed {hazard}."))
    if any(c.signs_of_manipulation_or_ai for c in checks):
        signals.append(_signal("photo_integrity", "Possible editing / AI image", -25, "Visible signs of editing or AI generation in at least one image."))
    if any(c.looks_like_screenshot_or_stock for c in checks):
        signals.append(_signal("photo_origin", "Screenshot or stock-like image", -15, "At least one image looks like a screenshot, news/stock photo or a photo of a screen."))
    return signals, vision


# ─── entry ──────────────────────────────────────────────────────────────────

def _suggestion(verdict: str, signals: list[dict[str, Any]], is_official: bool) -> str:
    supports = [str(s["label"]).lower() for s in signals if s["effect"] == "supports"]
    weakens = [str(s["label"]).lower() for s in signals if s["effect"] == "weakens"]
    if verdict == "Likely genuine":
        return "Likely real (" + ", ".join(supports[:3]) + "). Prioritise response; confirm on scene as usual."
    if verdict == "Possibly false":
        return (
            "Treat with caution (" + ", ".join(weakens[:3]) + "). Contact the reporter or check CCTV / "
            "nearby units before committing resources, but do not dismiss without checking."
        )
    if is_official:
        return ("Reported by an officer, but no independent data confirms it yet. Confirm on scene "
                "before committing large resources.")
    return "Not enough evidence either way. Call the reporter back or request a photo before dispatch."


def assess_credibility(supabase: Any, incident: dict[str, Any], family: str, hazard_obs: dict[str, Any]) -> dict[str, Any]:
    """Return the advisory ``credibility`` block (never raises)."""
    try:
        signals: list[dict[str, Any]] = []
        source_sig, is_official = _source_signal(supabase, incident)
        signals.append(source_sig)
        signals.append(_corroboration_signal(supabase, incident, family))
        conditions = _conditions_signal(family, hazard_obs or {})
        for sig in (
            conditions,
            _early_warning_signal(supabase, incident, family, conditions),
            _history_signal(supabase, incident, is_official),
            _detail_signal(incident, len(incident.get("media_urls") or [])),
        ):
            if sig is not None:
                signals.append(sig)
        photo_sigs, vision = _photo_signals(supabase, incident)
        signals.extend(photo_sigs)

        score = max(0, min(100, 50 + sum(int(s["points"]) for s in signals)))
        verdict: Verdict = "Likely genuine" if score >= 65 else ("Possibly false" if score <= 35 else "Needs verification")
        return {
            "status": "ok",
            "verdict": verdict,
            "score": score,
            "suggestion": _suggestion(verdict, signals, is_official),
            "signals": signals,
            "vision": vision,
            "is_official_source": is_official,
            "advisory_only": True,
            "note": "AI suggestion only. It never changes the report status; an officer decides.",
            "version": CREDIBILITY_VERSION,
        }
    except Exception as exc:  # noqa: BLE001 — never break the assessment
        logger.warning("credibility: assessment failed: %s", exc)
        return {"status": "failed", "reason": str(exc)[:200], "advisory_only": True, "version": CREDIBILITY_VERSION}


__all__ = ["assess_credibility", "CREDIBILITY_VERSION"]
