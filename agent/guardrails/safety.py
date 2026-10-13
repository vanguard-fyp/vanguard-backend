"""Content-safety guardrail for the Vanguard Agent AI System.

This is a deliberately **basic, deterministic** guardrail: it performs simple
plausibility and unsafe-content checks on free text before it is handed to a
reasoning node. It rejects empty/whitespace-only input and text that exceeds a
sane maximum length. More sophisticated checks (e.g. prompt-injection marker
detection, toxicity classifiers) are intentionally out of scope here and can be
layered on later without changing this function's signature.

Requirements: 14.1, 14.2.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["SafetyOutcome", "check_content_safety", "MAX_CONTENT_LENGTH"]

# Upper bound on accepted text length. Anything beyond this is treated as
# implausible for the agent's inputs and rejected. Tunable in future revisions.
MAX_CONTENT_LENGTH = 20_000


@dataclass
class SafetyOutcome:
    """Typed result of a content-safety check.

    Attributes:
        safe: ``True`` when the text passed every check.
        reasons: Human-readable reasons the text was rejected; empty when safe.
    """

    safe: bool
    reasons: list[str] = field(default_factory=list)


def check_content_safety(text: str) -> SafetyOutcome:
    """Run basic, deterministic plausibility checks on ``text``.

    Rejects:
    - empty or whitespace-only text, and
    - text longer than :data:`MAX_CONTENT_LENGTH` characters.

    Returns ``SafetyOutcome(safe=True, reasons=[])`` for acceptable text,
    otherwise ``safe=False`` with one reason per failed check. The result is
    fully deterministic for a given input.

    This is a basic guardrail and is intended to be extended with richer checks
    later (Req 14.1, 14.2).
    """
    reasons: list[str] = []

    if not text or not text.strip():
        reasons.append("content is empty or whitespace-only")

    if len(text) > MAX_CONTENT_LENGTH:
        reasons.append(
            f"content length {len(text)} exceeds maximum of {MAX_CONTENT_LENGTH}"
        )

    return SafetyOutcome(safe=not reasons, reasons=reasons)
