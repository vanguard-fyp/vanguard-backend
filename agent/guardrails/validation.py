"""Input validation guardrail for the Vanguard Agent AI System.

This guardrail runs **before** any reasoning node executes (Req 14.1). A caller
validates raw input against the expected Pydantic schema first; only when the
returned :class:`ValidationOutcome` is ``ok`` may it proceed to invoke the
agent's reasoning steps. When validation fails the caller MUST NOT invoke any
reasoning node (Req 14.2) — it returns the structured error instead.

Validation failures are logged through the shared agent logger so a parallel
logging stack is never introduced (Req 17.4).
"""

from __future__ import annotations

from typing import Any

from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError

from app.core.logger import logger

__all__ = ["ValidationOutcome", "validate_input"]


@dataclass
class ValidationOutcome:
    """Typed result of validating raw input against a Pydantic schema.

    Attributes:
        ok: ``True`` when ``raw`` validated cleanly against the schema.
        errors: Human-readable validation messages; empty when ``ok`` is True.
        data: The validated model instance when ``ok`` is True, else ``None``.
    """

    ok: bool
    errors: list[str] = field(default_factory=list)
    data: BaseModel | None = None


def _format_errors(exc: ValidationError) -> list[str]:
    """Turn a pydantic ``ValidationError`` into human-readable messages."""
    messages: list[str] = []
    for err in exc.errors():
        location = ".".join(str(part) for part in err.get("loc", ())) or "(root)"
        reason = err.get("msg", "invalid value")
        messages.append(f"{location}: {reason}")
    return messages


def validate_input(schema: type[BaseModel], raw: dict[str, Any]) -> ValidationOutcome:
    """Validate raw input against ``schema`` before any reasoning runs.

    Attempts ``schema.model_validate(raw)``. On success returns an outcome with
    ``ok=True`` and the validated model in ``data``. On a pydantic
    ``ValidationError`` returns ``ok=False`` with a list of human-readable
    error messages and ``data=None``; the failure is also logged.

    This is the pre-reasoning gate (Req 14.1): callers must not invoke any
    reasoning node when the returned outcome is not ``ok`` (Req 14.2).

    Requirements: 14.1, 14.2.
    """
    try:
        model = schema.model_validate(raw)
    except ValidationError as exc:
        errors = _format_errors(exc)
        logger.warning(
            "validate_input: %s validation failed (%d error(s)): %s",
            schema.__name__,
            len(errors),
            "; ".join(errors),
        )
        return ValidationOutcome(ok=False, errors=errors, data=None)

    return ValidationOutcome(ok=True, errors=[], data=model)
