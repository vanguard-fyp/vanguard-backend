"""The incident list shows the latest photo, including officers' private uploads."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.main import app
from app.services.incident import media_service as ms

PRIVATE = "storage://incident_media/"


def _signed(monkeypatch, seen):
    def fake(refs):
        seen.append(list(refs))
        return [{"ref": r, "url": f"https://signed/{r[-5:]}", "status": "available"} for r in refs]

    monkeypatch.setattr(ms, "resolve_media", fake)


def test_cover_is_the_newest_photo_and_skips_videos_and_phone_paths(monkeypatch):
    seen: list = []
    _signed(monkeypatch, seen)
    covers = ms.cover_photos([
        {"id": "a", "media_urls": ["https://x/old.jpg", PRIVATE + "b.jpg"]},  # officer added the second
        {"id": "b", "media_urls": [PRIVATE + "c.jpg", PRIVATE + "d.mp4"]},
        {"id": "c", "media_urls": ["/data/user/0/app/cache/img.jpg"]},
        {"id": "d", "media_urls": []},
    ])
    assert covers == {"a": "https://signed/b.jpg", "b": "https://signed/c.jpg"}
    assert len(seen) == 1  # one signing call for the whole list


def test_a_photo_that_cannot_be_signed_gives_no_cover(monkeypatch):
    monkeypatch.setattr(ms, "resolve_media", lambda refs: [{"ref": refs[0], "url": None, "status": "unavailable"}])
    assert ms.cover_photos([{"id": "a", "media_urls": [PRIVATE + "b.jpg"]}]) == {}


def _as(role):
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "role": role, "name": "T"}
    return TestClient(app)


def test_only_officers_can_read_covers(monkeypatch, fake_db):
    _signed(monkeypatch, [])
    fake_db.tables["incidents"][0]["media_urls"] = [PRIVATE + "b.jpg"]
    try:
        assert _as("Citizen Reporter").get("/api/v1/incidents/media-covers").status_code == 403
        ok = _as("NADMA Lead Officer").get("/api/v1/incidents/media-covers")
        assert ok.status_code == 200 and list(ok.json().values()) == ["https://signed/b.jpg"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
