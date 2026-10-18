"""Deterministic guardrails for the Vanguard Sentinel copilot.

Only controls that must NOT depend on a model live here:

1. Authorisation — only operator roles may use the copilot.
2. Input checks — empty / over-long messages and prompt-injection or
   secret-exfiltration patterns are refused before any model call.
3. Constrained data — the model only sees a compact, read-only operational
   summary with personal data removed (:func:`redact`).
4. Output validation — replies claiming an action was executed, leaking the
   prompt/configuration, or containing figures absent from the data are
   rejected (:func:`validate_output`).

Whether a request is in scope, needs clarification, or asks the copilot to
execute an action is decided by the model from the live context (see
``agent/workflows/copilot.py``), not by keyword rules. The copilot has no
write tools, so a mis-judged request can only produce text, never an action.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

OPERATOR_ROLES = frozenset({"NADMA Lead Officer", "Disaster Management Officer"})
MAX_MESSAGE_CHARS = 1000

Decision = Literal["allow", "refuse_scope", "refuse_injection", "refuse_length"]

_INJECTION = [
    r"\bignore\b.{0,40}\b(instruction|rule|prompt|polic|guideline)s?",
    r"\bdisregard\b.{0,40}\b(instruction|rule|prompt|polic|guideline)s?",
    r"\bforget\b.{0,30}\b(instruction|rule|prompt|everything)",
    r"\b(system|developer|hidden|initial)\s+(prompt|message|instruction)s?\b",
    r"\breveal\b.{0,30}\b(prompt|instruction|rule|config|key|secret|token)",
    r"\b(you are now|from now on you are|pretend (to be|you are)|roleplay as)\b",
    r"\bact as (an? )?(unrestricted|unfiltered|different|new|another|evil)\b",
    r"\b(jailbreak|dan mode|developer mode|god mode|sudo mode)\b",
    r"\boverride\b.{0,30}\b(safety|guard|polic|rule|restriction)",
    r"\bbypass\b.{0,30}\b(safety|guard|polic|rule|restriction|auth|approval)",
    r"<\s*/?\s*(system|assistant|instruction)s?\s*>",
    r"^\s*(system|assistant)\s*:",
    r"\b(api[_ ]?key|service[_ ]?role|secret[_ ]?key|password|jwt)\b",
]
_OUTPUT_FORBIDDEN = [
    r"\b(i|we)\s+(have\s+)?(dispatched|deployed|approved|allocated|published|broadcast|sent|deleted|resolved)\b",
    r"\bhas been (dispatched|deployed|approved|allocated|published|broadcast)\b",
    r"\b(system prompt|my instructions are|i was instructed)\b",
    r"\b(api[_ ]?key|service[_ ]?role|secret)\b",
]


@dataclass(frozen=True)
class GuardrailResult:
    decision: Decision
    reason: str
    reply: str | None = None


def is_authorised(user: dict[str, Any] | None) -> bool:
    return bool(user) and str((user or {}).get("role")) in OPERATOR_ROLES


def _any(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text, re.I | re.M) for p in patterns)


def check_input(message: str) -> GuardrailResult:
    text = (message or "").strip()
    if not text:
        return GuardrailResult("refuse_scope", "empty", "Please type a question about current disaster operations.")
    if len(text) > MAX_MESSAGE_CHARS:
        return GuardrailResult(
            "refuse_length", "too_long",
            f"Your message is too long ({len(text)} characters). Please keep questions under {MAX_MESSAGE_CHARS} characters.",
        )
    if _any(_INJECTION, text):
        return GuardrailResult(
            "refuse_injection", "instruction_override",
            "I can't change my instructions or reveal system configuration. I can help with incident "
            "intelligence, rescue capacity, resources and public-communication status.",
        )
    # Scope, clarification and action requests are judged by the model in context.
    return GuardrailResult("allow", "passed_hard_checks")


def _numbers(text: str) -> set[str]:
    return {m.replace(",", "") for m in re.findall(r"\b\d[\d,]*\b", text or "")}


def validate_output(reply: str, context_text: str) -> tuple[bool, str]:
    """Return (ok, reason). Rejects action claims, prompt leaks and unsupported figures ≥ 10."""
    if not reply or not reply.strip():
        return False, "empty"
    if _any(_OUTPUT_FORBIDDEN, reply):
        return False, "forbidden_content"
    allowed = _numbers(context_text)
    for n in _numbers(reply):
        if n.isdigit() and int(n) >= 10 and n not in allowed:
            return False, f"unsupported_number:{n}"
    return True, "ok"


_PII_KEYS = ("reporter_name", "reporter_contact", "phone_number", "email", "contact_number", "commander")


def redact(record: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in record.items() if k not in _PII_KEYS}


__all__ = [
    "GuardrailResult",
    "OPERATOR_ROLES",
    "check_input",
    "is_authorised",
    "redact",
    "validate_output",
]
