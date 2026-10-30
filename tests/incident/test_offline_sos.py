"""An SOS queued on the phone while offline keeps the time it was made."""

from datetime import timedelta

from app.models.incident import AssistanceRequestCreate
from app.services.base import get_myr_now
from app.services.mobile.assistance_service import create_assistance_request


def _sos(**extra):
    return AssistanceRequestCreate(description="Trapped on roof", location="Kg Sireh", lat=6.12, lng=102.24, **extra)


def test_queued_sos_keeps_its_request_time_in_myr(fake_db):
    asked = get_myr_now() - timedelta(minutes=40)
    row = create_assistance_request(_sos(requested_at=asked))
    assert row["created_at"] == asked.isoformat()
    assert row["created_at"].endswith("+08:00")


def test_request_time_from_the_future_or_too_old_is_ignored(fake_db):
    for when in (get_myr_now() + timedelta(hours=1), get_myr_now() - timedelta(days=10)):
        row = create_assistance_request(_sos(requested_at=when))
        assert row["created_at"] != when.isoformat()
