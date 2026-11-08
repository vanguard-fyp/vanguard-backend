"""Who lives in a district: DOSM poverty and age figures shown beside a warning.

Poverty says nothing about whether a flood will happen, so this is context for
the officer only: it never enters a hazard score, an alarm or the back-test,
and no combined "risk" number is made from it. A district without figures
(Sarawak's divisions, for now) simply has no profile.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.services.intelligence.official_warnings import _norm

DATA_FILE = Path(__file__).resolve().parent / "data" / "district_profile.json"

_data: dict[str, Any] | None = None


def _load() -> dict[str, Any]:
    global _data
    if _data is None:
        _data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return _data


def for_district(state: Any, district: Any) -> dict[str, Any] | None:
    """The district's figures with their years and source, or None when it has none."""
    data = _load()
    row = data["districts"].get(f"{_norm(state)}|{_norm(district)}")
    if row is None:
        return None
    year = data["state_poverty_year"] if row["poverty_scope"] == "state" else data["poverty_year"]
    return {**row, "district": district, "poverty_year": year, "population_year": data["population_year"],
            "source": "DOSM"}


def attach(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add ``district_profile`` to each prediction, for its named (worst) district."""
    for row in rows:
        row["district_profile"] = for_district(row.get("state"), row.get("district"))
    return rows


__all__ = ["attach", "for_district"]
