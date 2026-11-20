"""SITREP PDF: incident time in Malaysia time, location without repeats."""
from datetime import datetime, timezone

from app.services.export.export_service import _fmt_myr, _join_place


def test_utc_time_is_shown_in_malaysia_time():
    assert _fmt_myr("2026-11-09T09:30:00.18+00:00") == "09/11/2026 17:30 MYT"
    assert _fmt_myr("2026-11-09T09:30:00Z") == "09/11/2026 17:30 MYT"
    assert _fmt_myr(datetime(2026, 11, 9, 9, 30, tzinfo=timezone.utc)) == "09/11/2026 17:30 MYT"


def test_time_without_zone_is_taken_as_malaysia_time():
    assert _fmt_myr("2026-11-09T17:30:00") == "09/11/2026 17:30 MYT"


def test_missing_or_unreadable_time():
    assert _fmt_myr(None) == "-"
    assert _fmt_myr("soon") == "soon"


def test_location_does_not_repeat():
    assert _join_place(
        "Batak Rabit, Teluk Intan, Hilir Perak, Perak, 36000, Malaysia",
        "Teluk Intan",
        "Perak",
    ) == "Batak Rabit, Teluk Intan, Hilir Perak, Perak, 36000, Malaysia"


def test_short_location_gets_district_and_state():
    assert _join_place("Taman Sri Muda", "Shah Alam", "Selangor") == "Taman Sri Muda, Shah Alam, Selangor"
    assert _join_place(None, "", "Selangor") == "Selangor"


def test_a_state_inside_a_district_name_is_kept():
    assert _join_place("Hilir Perak", "Perak") == "Hilir Perak, Perak"


def test_postcode_is_not_repeated():
    assert _join_place("43000 Kajang", "Selangor", "43000") == "43000 Kajang, Selangor"
    assert _join_place("43000", "43000 Kajang") == "43000 Kajang"
    assert _join_place("36000 Teluk Intan, Perak", "Teluk Intan", "Perak") == "36000 Teluk Intan, Perak"


def test_stored_values_are_shown_in_malay():
    from app.services.export.export_service import _ms

    assert _ms("Medium") == "Sederhana"
    assert _ms("Level 2: State") == "Tahap 2: Negeri"
    assert _ms("Sensor Alert") == "Amaran Sensor"
    assert _ms("None") == "Tiada"
    assert _ms("Deployed") == "Dikerah"
    assert _ms("Bomba Teluk Intan") == "Bomba Teluk Intan"
    assert _ms(None) == "-"


def test_ai_markdown_is_formatted_not_shown():
    from app.services.export.export_service import _md_to_pdf

    out = _md_to_pdf("**Risk:** high & rising\n- Evacuate *now*\n## Next")
    assert "**" not in out
    assert "<b>Risk:</b> high &amp; rising" in out
    assert "• Evacuate <i>now</i>" in out
    assert "<b>Next</b>" in out
    assert _md_to_pdf(None) == ""


def test_markup_builds_in_reportlab():
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph

    from app.services.export.export_service import _md_to_pdf

    text = _md_to_pdf("**Bold** a < b\nhttp://x.org/?a=1&b=2\n* item with *em*")
    Paragraph(text, getSampleStyleSheet()["Normal"]).wrap(400, 800)
