"""Population estimation tools (deterministic).

Pure-code, network-free estimation of the population affected by a hazard in a
district. No LLM and no I/O are involved, so the same inputs always yield the
same output (Req 11.2). This keeps the figure auditable and reproducible for
downstream risk scoring.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Base district population lookup (approximate resident populations).
# Keys are lower-cased for case-insensitive matching. Districts not listed fall
# back to _DEFAULT_BASE_POPULATION so the estimate degrades gracefully.
# ---------------------------------------------------------------------------
_DISTRICT_BASE_POPULATION: dict[str, int] = {
    "kuala lumpur": 1_980_000,
    "petaling": 2_200_000,
    "klang": 1_000_000,
    "johor bahru": 1_640_000,
    "george town": 710_000,
    "ipoh": 760_000,
    "kuantan": 610_000,
    "kota bharu": 490_000,
    "kuching": 710_000,
    "kota kinabalu": 500_000,
    "shah alam": 640_000,
    "seremban": 560_000,
    "melaka tengah": 490_000,
    "kangar": 90_000,
    "kuala terengganu": 410_000,
}

# Fallback base population for any district not in the lookup table.
_DEFAULT_BASE_POPULATION = 300_000

# ---------------------------------------------------------------------------
# Hazard exposure multipliers: the fraction of a district's population plausibly
# exposed to a hazard of this type at full intensity. Keys are lower-cased.
# Unknown hazards use _DEFAULT_HAZARD_MULTIPLIER.
# ---------------------------------------------------------------------------
_HAZARD_MULTIPLIER: dict[str, float] = {
    "flood": 0.30,
    "landslide": 0.08,
    "earthquake": 0.25,
    "tsunami": 0.40,
    "tropical cyclone": 0.35,
    "storm": 0.20,
    "haze": 0.50,
    "wildfire": 0.12,
    "forest fire / wildfire": 0.12,
    "drought": 0.45,
    "volcanic eruption": 0.15,
    "fire": 0.05,
}

# Fallback hazard multiplier for an unrecognised hazard type.
_DEFAULT_HAZARD_MULTIPLIER = 0.15


def estimate_affected(district: str, hazard: str, intensity: float) -> int:
    """Deterministically estimate the population affected by a hazard.

    Formula (pure code, no LLM, no network)::

        base       = district base population (lookup table, else default)
        multiplier = hazard exposure multiplier (lookup table, else default)
        i          = clamp(intensity, 0.0, 1.0)
        affected   = floor(base * multiplier * i)

    The result is clamped to a non-negative integer. Because every term is a
    deterministic function of the inputs, identical inputs always produce an
    identical output.

    Args:
        district: District name (case-insensitive); unknown districts use a
            default base population.
        hazard: Hazard type (case-insensitive); unknown hazards use a default
            exposure multiplier.
        intensity: Hazard intensity in [0.0, 1.0]; values outside the range are
            clamped before use.

    Returns:
        A non-negative integer estimate of the affected population.
    """
    base = _DISTRICT_BASE_POPULATION.get(
        (district or "").strip().lower(), _DEFAULT_BASE_POPULATION
    )
    multiplier = _HAZARD_MULTIPLIER.get(
        (hazard or "").strip().lower(), _DEFAULT_HAZARD_MULTIPLIER
    )

    # Clamp intensity into [0.0, 1.0].
    clamped_intensity = min(1.0, max(0.0, float(intensity)))

    affected = int(base * multiplier * clamped_intensity)
    return max(0, affected)


__all__ = ["estimate_affected"]
