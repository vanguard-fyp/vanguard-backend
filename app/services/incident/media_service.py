"""Incident photo/video storage (private Supabase Storage bucket).

* Files are uploaded by the backend (service role) to the PRIVATE bucket
  ``incident_media``; the bucket has no public/anon policies.
* The incident row stores only a short reference ``storage://incident_media/<path>``
  in ``incidents.media_urls`` — never base64 payloads.
* Clients obtain short-lived signed URLs from ``GET /incidents/{id}/media``.
* Legacy http(s) URLs (e.g. mobile ``citizen_reports`` public URLs) are passed
  through unchanged so existing records keep working.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.core.logger import logger
from app.services.base import require_supabase

BUCKET = "incident_media"
REF_PREFIX = f"storage://{BUCKET}/"
SIGNED_URL_TTL_SECONDS = 15 * 60

IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
VIDEO_TYPES = {"video/mp4": "mp4", "video/quicktime": "mov", "video/webm": "webm"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_VIDEO_BYTES = 50 * 1024 * 1024


def _sniff(data: bytes) -> str | None:
    """Identify the real content type from magic bytes (client type is not trusted)."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "video/webm"
    if data[4:8] == b"ftyp":
        brand = data[8:12]
        return "video/quicktime" if brand == b"qt  " else "video/mp4"
    return None


def validate_upload(data: bytes, declared_type: str | None) -> tuple[str, str]:
    """Return (content_type, extension) or raise 415/413/422."""
    if not data:
        raise HTTPException(status_code=422, detail="The file is empty.")
    sniffed = _sniff(data)
    if sniffed is None or sniffed not in {**IMAGE_TYPES, **VIDEO_TYPES}:
        raise HTTPException(
            status_code=415,
            detail="Unsupported file type. Allowed: JPEG, PNG, WebP images and MP4, MOV, WebM videos.",
        )
    if declared_type and declared_type.split(";")[0].strip() not in (sniffed, "application/octet-stream"):
        # Declared type disagrees with the content: trust the content but only
        # if it is in the same family (image vs video); otherwise reject.
        if declared_type.split("/")[0] != sniffed.split("/")[0]:
            raise HTTPException(status_code=415, detail="File content does not match its declared type.")
    limit = MAX_IMAGE_BYTES if sniffed in IMAGE_TYPES else MAX_VIDEO_BYTES
    if len(data) > limit:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Limit is {limit // (1024 * 1024)} MB for this type.",
        )
    ext = IMAGE_TYPES.get(sniffed) or VIDEO_TYPES[sniffed]
    return sniffed, ext


def upload_incident_media(data: bytes, declared_type: str | None, uploader_id: str | None) -> dict[str, Any]:
    content_type, ext = validate_upload(data, declared_type)
    now = datetime.now(UTC)
    path = f"incidents/{now:%Y/%m}/{uuid.uuid4().hex}.{ext}"
    supabase = require_supabase()
    try:
        supabase.storage.from_(BUCKET).upload(
            path=path,
            file=data,
            file_options={"content-type": content_type, "upsert": "false"},
        )
    except Exception as exc:
        logger.error("incident media upload failed (%s bytes, %s): %s", len(data), content_type, exc)
        raise HTTPException(
            status_code=502,
            detail="Media storage is unavailable. The file was not uploaded; please retry.",
        ) from exc
    return {
        "ref": REF_PREFIX + path,
        "content_type": content_type,
        "kind": "video" if content_type in VIDEO_TYPES else "image",
        "size_bytes": len(data),
        "uploaded_by_user_id": uploader_id,
        "uploaded_at": now.isoformat(),
    }


def cover_photos(incidents: list[dict[str, Any]]) -> dict[str, str]:
    """{incident id: viewable URL} of each incident's most recently added photo."""
    videos = {f".{ext}" for ext in VIDEO_TYPES.values()}
    latest: dict[str, str] = {}
    for inc in incidents:
        for ref in reversed(inc.get("media_urls") or []):
            viewable = ref.startswith(REF_PREFIX) or ref.startswith("http")
            if viewable and not any(ref.lower().split("?")[0].endswith(v) for v in videos):
                latest[str(inc["id"])] = ref
                break
    urls = {e["ref"]: e.get("url") for e in resolve_media(sorted(set(latest.values())))
            if e.get("status") == "available"} if latest else {}
    return {iid: str(urls[ref]) for iid, ref in latest.items() if urls.get(ref)}


def resolve_media(refs: list[str]) -> list[dict[str, Any]]:
    """Return viewable entries for stored references (signed URLs for private refs)."""
    out: list[dict[str, Any]] = []
    private_paths = [r[len(REF_PREFIX):] for r in refs if r.startswith(REF_PREFIX)]
    signed: dict[str, str] = {}
    if private_paths:
        try:
            supabase = require_supabase()
            res = supabase.storage.from_(BUCKET).create_signed_urls(private_paths, SIGNED_URL_TTL_SECONDS)
            for item in res or []:
                path = item.get("path") if isinstance(item, dict) else getattr(item, "path", None)
                url = (
                    item.get("signedURL") or item.get("signedUrl")
                    if isinstance(item, dict)
                    else getattr(item, "signed_url", None)
                )
                if path and url:
                    signed[str(path)] = str(url)
        except Exception as exc:  # noqa: BLE001
            logger.warning("signed URL generation failed: %s", exc)
    for ref in refs:
        if ref.startswith(REF_PREFIX):
            path = ref[len(REF_PREFIX):]
            ext = path.rsplit(".", 1)[-1].lower()
            out.append(
                {
                    "ref": ref,
                    "url": signed.get(path),
                    "kind": "video" if ext in VIDEO_TYPES.values() else "image",
                    "status": "available" if path in signed else "unavailable",
                    "expires_in_seconds": SIGNED_URL_TTL_SECONDS if path in signed else None,
                }
            )
        elif ref.startswith("http://") or ref.startswith("https://"):
            lower = ref.lower().split("?")[0]
            out.append(
                {
                    "ref": ref,
                    "url": ref,
                    "kind": "video" if lower.endswith((".mp4", ".mov", ".webm")) else "image",
                    "status": "available",
                    "expires_in_seconds": None,
                }
            )
        else:
            out.append({"ref": "legacy-inline", "url": None, "kind": "image", "status": "unsupported", "expires_in_seconds": None})
    return out


__all__ = ["BUCKET", "REF_PREFIX", "validate_upload", "upload_incident_media", "resolve_media"]
