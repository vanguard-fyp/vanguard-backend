"""Authority guardrail — the single HIL + RBAC enforcement point (Req 14.3, 14.4).

This module is the **only** place where the three irreversible side effects of
the agent system are authorised:

* ``PUBLISH``          — writing an active ``announcements`` row.
* ``DISPATCH``         — writing ``missions`` / ``mission_assignments`` rows.
* ``INVENTORY_COMMIT`` — decrementing ``warehouse_inventory`` stock.

Every one of these requires **both** gates to pass (Req 3.13, 4.5, 4.6, 5.4,
14.3, 14.4):

1. A recorded :class:`HILApproval` whose ``action`` matches the side effect
   being attempted (human-in-the-loop), and
2. An operator holding one of the :class:`RBACRole` tiers permitted for that
   action (role-based access control).

``authorize`` combines both gates and is the recommended entry point; the two
single-gate helpers (:func:`require_hil_approval`, :func:`require_role`) are
exposed for callers that enforce the gates at different points in a graph.

Denials are logged through the shared agent logger so no parallel logging stack
is introduced (Req 17.4).

Role-string normalisation
-------------------------
The design names four authority tiers (Incident Commander, EOC Response
Coordinator, Logistics Manager, Field Officer). The live ``users`` table only
carries the two web-admin role strings ``"NADMA Lead Officer"`` and
``"Disaster Management Officer"`` (plus citizen/bot roles that never authorise a
side effect). :func:`normalise_role` maps arbitrary role strings onto the design
tiers, case-insensitively and tolerant of surrounding whitespace:

====================================  ==============================
Real / incoming role string           RBACRole tier
====================================  ==============================
``NADMA Lead Officer``                 ``INCIDENT_COMMANDER`` (superadmin)
``Disaster Management Officer``        ``EOC_RESPONSE_COORDINATOR``
``Logistics Manager``                  ``LOGISTICS_MANAGER``
``Field Officer``                      ``FIELD_OFFICER``
(the tier names themselves, any case)  the matching tier
anything else (e.g. ``Citizen Reporter``)  ``None`` (no authority)
====================================  ==============================

The design tier *values* are themselves accepted so an upstream layer that has
already resolved a user to a tier can pass that string straight through.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel

from app.core.logger import logger
from app.services.base import get_myr_now_iso

__all__ = [
    "SideEffectAction",
    "RBACRole",
    "HILApproval",
    "AuthorityOutcome",
    "REQUIRED_ROLES",
    "normalise_role",
    "require_hil_approval",
    "require_role",
    "authorize",
]


class SideEffectAction(StrEnum):
    """The three — and only three — irreversible side effects gated here."""

    PUBLISH = "publish"
    DISPATCH = "dispatch"
    INVENTORY_COMMIT = "inventory_commit"


class RBACRole(StrEnum):
    """The four authority tiers defined by the design.

    These are the *tiers* used for authorisation decisions, not the raw role
    strings stored in the ``users`` table. Use :func:`normalise_role` to map an
    incoming role string onto one of these.
    """

    INCIDENT_COMMANDER = "Incident Commander"
    EOC_RESPONSE_COORDINATOR = "EOC Response Coordinator"
    LOGISTICS_MANAGER = "Logistics Manager"
    FIELD_OFFICER = "Field Officer"


# Mapping of concrete / incoming role strings (lower-cased) to a design tier.
# The live users table only has the two web-admin roles; the design-tier names
# are also accepted so a pre-resolved tier string passes straight through.
_ROLE_ALIASES: dict[str, RBACRole] = {
    # Real role strings from the users table.
    "nadma lead officer": RBACRole.INCIDENT_COMMANDER,
    "disaster management officer": RBACRole.EOC_RESPONSE_COORDINATOR,
    # Design-tier names (so an already-resolved tier string is accepted).
    "incident commander": RBACRole.INCIDENT_COMMANDER,
    "eoc response coordinator": RBACRole.EOC_RESPONSE_COORDINATOR,
    "logistics manager": RBACRole.LOGISTICS_MANAGER,
    "field officer": RBACRole.FIELD_OFFICER,
}


# Which authority tiers may authorise each side effect (Req 14.4).
REQUIRED_ROLES: dict[SideEffectAction, frozenset[RBACRole]] = {
    SideEffectAction.PUBLISH: frozenset(
        {RBACRole.INCIDENT_COMMANDER, RBACRole.EOC_RESPONSE_COORDINATOR}
    ),
    SideEffectAction.DISPATCH: frozenset(
        {RBACRole.INCIDENT_COMMANDER, RBACRole.EOC_RESPONSE_COORDINATOR}
    ),
    SideEffectAction.INVENTORY_COMMIT: frozenset(
        {RBACRole.INCIDENT_COMMANDER, RBACRole.LOGISTICS_MANAGER}
    ),
}


class HILApproval(BaseModel):
    """A recorded human-in-the-loop approval for a single side effect.

    An approval only authorises the ``action`` it names; it cannot be replayed
    against a different side effect.
    """

    approver_user_id: str
    approver_role: str
    action: SideEffectAction
    approved_at: str = ""
    note: str | None = None

    def model_post_init(self, __context: object) -> None:  # noqa: D401
        """Stamp ``approved_at`` with the current MYR time when not provided."""
        if not self.approved_at:
            # object.__setattr__ keeps this working even if the model is frozen.
            object.__setattr__(self, "approved_at", get_myr_now_iso())


class AuthorityOutcome(BaseModel):
    """Typed result of an authority check.

    When ``allowed`` is ``False`` the ``reason`` explains the denial so callers
    can surface a structured error instead of performing the side effect.
    """

    allowed: bool
    reason: str | None = None


def normalise_role(user_role: str | RBACRole | None) -> RBACRole | None:
    """Map an arbitrary role string onto a design :class:`RBACRole` tier.

    Accepts the real ``users`` table role strings, the design-tier names
    themselves, or an :class:`RBACRole` instance. Matching is case-insensitive
    and tolerant of surrounding whitespace. Returns ``None`` for any role that
    carries no authority (e.g. ``"Citizen Reporter"``) or for ``None``.
    """
    if user_role is None:
        return None
    if isinstance(user_role, RBACRole):
        return user_role
    return _ROLE_ALIASES.get(user_role.strip().lower())


def require_hil_approval(
    action: SideEffectAction, approval: HILApproval | None
) -> AuthorityOutcome:
    """Gate a side effect on a matching recorded HIL approval (Req 14.3).

    Allowed only when ``approval`` is not ``None`` **and** its ``action`` equals
    the ``action`` being attempted. Otherwise the outcome is a denial with the
    reason ``"HIL approval required"`` and the denial is logged.
    """
    if approval is not None and approval.action == action:
        return AuthorityOutcome(allowed=True)

    if approval is None:
        logger.warning(
            "authority: HIL approval required for %s but none was supplied",
            action.value,
        )
    else:
        logger.warning(
            "authority: HIL approval mismatch for %s (approval authorises %s)",
            action.value,
            approval.action.value,
        )
    return AuthorityOutcome(allowed=False, reason="HIL approval required")


def _required_role_names(action: SideEffectAction) -> str:
    """Return a stable, human-readable list of permitted tier names."""
    return ", ".join(sorted(role.value for role in REQUIRED_ROLES[action]))


def require_role(user_role: str | RBACRole, action: SideEffectAction) -> AuthorityOutcome:
    """Gate a side effect on the operator's RBAC tier (Req 14.4).

    ``user_role`` is normalised via :func:`normalise_role` and the side effect
    is allowed only when the resulting tier is in ``REQUIRED_ROLES[action]``.
    Otherwise the outcome is a denial whose reason names the required tiers, and
    the denial is logged.
    """
    tier = normalise_role(user_role)
    if tier is not None and tier in REQUIRED_ROLES[action]:
        return AuthorityOutcome(allowed=True)

    required = _required_role_names(action)
    seen = user_role.value if isinstance(user_role, RBACRole) else user_role
    logger.warning(
        "authority: role '%s' (tier=%s) may not authorise %s; requires one of: %s",
        seen,
        tier.value if tier is not None else "none",
        action.value,
        required,
    )
    return AuthorityOutcome(
        allowed=False,
        reason=f"Role not permitted for {action.value}; requires one of: {required}",
    )


def authorize(
    action: SideEffectAction,
    user_role: str | RBACRole,
    approval: HILApproval | None,
) -> AuthorityOutcome:
    """Full authority check — both the RBAC tier **and** HIL approval must pass.

    This is the recommended single entry point for the three gated side effects:
    the role gate is checked first, then the HIL approval gate. The outcome is
    allowed only when both gates pass; otherwise the first failing gate's reason
    is returned (Req 3.13, 4.5, 4.6, 5.4, 14.3, 14.4).
    """
    role_outcome = require_role(user_role, action)
    if not role_outcome.allowed:
        return role_outcome

    hil_outcome = require_hil_approval(action, approval)
    if not hil_outcome.allowed:
        return hil_outcome

    return AuthorityOutcome(allowed=True)
