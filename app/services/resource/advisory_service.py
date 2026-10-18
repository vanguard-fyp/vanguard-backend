"""AI inventory analytics and resource-request recommendations (advisory only).

Deterministic findings are computed here in code; the language model is used
only to phrase an explanation (numbers in, words out) and its output is checked
for unsupported figures. Nothing in this module changes stock: committing an
allocation remains the human approval endpoint
(``POST /resources/requests/{id}/approve``), which re-validates stock at commit
time with optimistic concurrency.
"""

from __future__ import annotations

import threading
import time

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.core.logger import logger
from app.services.base import require_supabase
from app.services.system.settings_service import setting

STALE_INVENTORY_DAYS = 30  # default; runtime value: setting("STALE_INVENTORY_DAYS")
SURPLUS_MULTIPLE = 3  # stock ≥ 3 × threshold with no pending demand


def _parse(ts: Any) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ---------------------------------------------------------------------------
# Deterministic inventory analytics
# ---------------------------------------------------------------------------
def analyse_inventory(
    inventory: list[dict[str, Any]],
    pending_requests: list[dict[str, Any]],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Pure function: per-item stock risk and cross-warehouse transfer options."""
    now = now or datetime.now(UTC)
    demand: dict[tuple[str, str], int] = defaultdict(int)
    for r in pending_requests:
        key = (str(r.get("resource_type_id")), str(r.get("warehouse_id")))
        demand[key] += max(0, int(r.get("quantity_requested") or 0))

    items: list[dict[str, Any]] = []
    for row in inventory:
        rt, wh = str(row.get("resource_type_id")), str(row.get("warehouse_id"))
        stock = max(0, int(row.get("stock_level") or 0))
        threshold = max(0, int(row.get("min_threshold") or 0))
        pending = demand.get((rt, wh), 0)
        updated = _parse(row.get("updated_at"))
        stale = updated is None or now - updated > timedelta(days=setting("STALE_INVENTORY_DAYS"))
        shortfall = max(0, pending - stock)
        after = stock - pending
        if stock == 0:
            risk = "critical"
        elif shortfall > 0 or after <= threshold:
            risk = "high" if shortfall > 0 else "elevated"
        else:
            risk = "normal"
        surplus = stock - max(threshold, pending) if (pending == 0 and threshold > 0 and stock >= SURPLUS_MULTIPLE * threshold) else 0
        items.append(
            {
                "inventory_id": row.get("id"),
                "resource_type_id": rt,
                "warehouse_id": wh,
                "item_name": (row.get("resource_types") or {}).get("name") if isinstance(row.get("resource_types"), dict) else row.get("item_name"),
                "unit": (row.get("resource_types") or {}).get("unit") if isinstance(row.get("resource_types"), dict) else row.get("unit"),
                "warehouse_name": (row.get("warehouses") or {}).get("name") if isinstance(row.get("warehouses"), dict) else None,
                "stock_level": stock,
                "min_threshold": threshold,
                "pending_demand": pending,
                "stock_after_pending": after,
                "shortfall": shortfall,
                "surplus": max(0, surplus),
                "risk": risk,
                "data_updated_at": row.get("updated_at"),
                "data_stale": stale,
            }
        )

    # Transfer options: a surplus of the same type elsewhere covering a shortfall.
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        by_type[it["resource_type_id"]].append(it)
    for it in items:
        need = it["shortfall"] or (max(0, it["min_threshold"] - it["stock_after_pending"]) if it["risk"] in ("critical", "high", "elevated") else 0)
        options = []
        for other in by_type[it["resource_type_id"]]:
            if other is it:
                continue
            spare = other["stock_after_pending"] - other["min_threshold"]
            if spare > 0 and need > 0:
                options.append({"warehouse_id": other["warehouse_id"], "warehouse_name": other["warehouse_name"], "spare_quantity": spare})
        options.sort(key=lambda o: (-o["spare_quantity"], str(o["warehouse_id"])))
        it["transfer_options"] = options[:3]
        it["reorder_quantity"] = need

    order = {"critical": 0, "high": 1, "elevated": 2, "normal": 3}
    items.sort(key=lambda i: (order[i["risk"]], -i["shortfall"], str(i["item_name"] or ""), str(i["warehouse_id"])))
    summary = {
        "items": len(items),
        "critical": sum(1 for i in items if i["risk"] == "critical"),
        "high": sum(1 for i in items if i["risk"] == "high"),
        "elevated": sum(1 for i in items if i["risk"] == "elevated"),
        "with_surplus": sum(1 for i in items if i["surplus"] > 0),
        "stale_records": sum(1 for i in items if i["data_stale"]),
        "pending_requests": len(pending_requests),
    }
    return {"summary": summary, "items": items}


class _StockExplanation(BaseModel):
    overview: str = Field(min_length=1, max_length=900)
    priorities: list[str] = Field(default_factory=list, max_length=5)
    caveats: list[str] = Field(default_factory=list, max_length=4)


# LLM explanations are requested by the officer (never on page load) and cached
# by a fingerprint of the facts: the same stock situation is explained once.
# A failed call is remembered briefly so a down/rate-limited model is not
# hammered by repeated clicks.
_EXPLAIN_TTL_OK = 6 * 3600.0
_EXPLAIN_TTL_FAILED = 10 * 60.0
_explain_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_explain_lock = threading.Lock()
NOT_REQUESTED = {"status": "not_requested", "reason": "Ask for an AI explanation to generate one."}


def _fingerprint(kind: str, facts: dict[str, Any]) -> str:
    import hashlib
    import json

    return hashlib.sha256(f"{kind}|{json.dumps(facts, sort_keys=True, default=str)}".encode()).hexdigest()


def clear_explanation_cache() -> None:
    with _explain_lock:
        _explain_cache.clear()


def _explain(kind: str, facts: dict[str, Any], schema: type[BaseModel]) -> dict[str, Any]:
    """Cached LLM explanation (see above). Never raises."""
    key = _fingerprint(kind, facts)
    now = time.monotonic()
    with _explain_lock:
        hit = _explain_cache.get(key)
        if hit and hit[0] > now:
            return {**hit[1], "cached": True}
    result = _explain_uncached(kind, facts, schema)
    ttl = _EXPLAIN_TTL_OK if result.get("status") in ("ok", "flagged") else _EXPLAIN_TTL_FAILED
    with _explain_lock:
        _explain_cache[key] = (now + ttl, result)
    return result


def _explain_uncached(kind: str, facts: dict[str, Any], schema: type[BaseModel]) -> dict[str, Any]:
    from agent.models.llm import is_configured, last_used_model

    if not is_configured():
        return {"status": "unavailable", "reason": "LLM not configured."}
    import json

    from app.services.intelligence.reasoning import find_unsupported_numbers

    prompt = (
        "You assist a disaster-logistics officer. Explain the computed findings below in plain "
        "English. Use only these facts; do not introduce new numbers, locations or items. "
        "This is advisory: never say stock has been allocated, moved or ordered.\n"
        f"TASK: {kind}\n<facts>\n{json.dumps(facts, default=str)}\n</facts>\nReturn JSON."
    )
    try:
        from agent.models.llm import generate_structured

        out = generate_structured(prompt, schema)
        data = out.model_dump()
    except Exception as exc:  # noqa: BLE001
        logger.warning("resource advisory explanation failed: %s", exc)
        return {"status": "failed", "reason": "Explanation unavailable."}
    texts = [v for v in data.values() if isinstance(v, str)] + [
        x for v in data.values() if isinstance(v, list) for x in v if isinstance(x, str)
    ]
    flags = find_unsupported_numbers(texts, facts)
    return {
        "status": "flagged" if flags else "ok",
        "source": "llm",
        "model": last_used_model(),
        "unsupported_numbers": flags,
        **data,
    }


def get_stock_advisory(warehouse_id: str | None = None, *, explain: bool = False) -> dict[str, Any]:
    supabase = require_supabase()
    try:
        q = supabase.table("warehouse_inventory").select("*, resource_types(name, unit), warehouses(name)")
        if warehouse_id:
            q = q.eq("warehouse_id", warehouse_id)
        inventory = list(q.execute().data or [])
        pend = list(
            supabase.table("resource_requests").select("id, resource_type_id, warehouse_id, quantity_requested, urgency")
            .eq("status", "Pending Approval").execute().data or []
        )
    except Exception as exc:
        logger.error("stock advisory data load failed: %s", exc)
        raise HTTPException(status_code=503, detail="Inventory data is unavailable.") from exc
    analysis = analyse_inventory(inventory, pend)
    top = [
        {k: i[k] for k in ("item_name", "warehouse_name", "stock_level", "min_threshold", "pending_demand", "shortfall", "risk", "surplus")}
        for i in analysis["items"][:8]
    ]
    explanation = (
        _explain("inventory risk overview", {"summary": analysis["summary"], "top_items": top}, _StockExplanation)
        if explain else NOT_REQUESTED
    )
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "method": (
            "Deterministic: pending demand = Pending Approval requests per (type, warehouse); "
            "shortfall = max(0, pending − stock); risk critical if stock = 0, high if shortfall > 0, "
            "elevated if stock after pending ≤ min threshold; surplus if stock ≥ 3 × threshold with no "
            f"pending demand; records not updated for {setting('STALE_INVENTORY_DAYS')} days are flagged stale. "
            "No consumption history exists, so days-of-cover is not computed."
        ),
        **analysis,
        "explanation": explanation,
        "advisory_only": True,
    }


# ---------------------------------------------------------------------------
# Request recommendation
# ---------------------------------------------------------------------------
class _RequestExplanation(BaseModel):
    rationale: str = Field(min_length=1, max_length=700)
    considerations: list[str] = Field(default_factory=list, max_length=4)


Decision = Literal["approve_full", "approve_partial", "cannot_fulfil", "insufficient_data", "choose_depot"]


def decide(requested: int, available: int | None) -> tuple[Decision, int]:
    if available is None:
        return "insufficient_data", 0
    if available >= requested:
        return "approve_full", requested
    if available > 0:
        return "approve_partial", available
    return "cannot_fulfil", 0


URGENCY_RANK = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
# Critical/High requests may draw a depot below its safety level; Medium/Low may not.
MAY_USE_SAFETY_STOCK = {"Critical", "High"}


def plan_allocation(
    *,
    requested: int,
    urgency: str | None,
    unit: str,
    depot_name: str,
    stock: int | None,
    min_threshold: int,
    ahead: list[dict[str, Any]],
    alternatives: list[dict[str, Any]],
    incident: dict[str, Any] | None,
) -> dict[str, Any]:
    """Deterministic allocation plan for one pending request. Pure function.

    ahead        — pending requests for the same item and depot that come first
                   (more urgent, or equally urgent and older): [{display_id, quantity, urgency}]
    alternatives — other depots with spare stock above their safety level:
                   [{warehouse_id, warehouse_name, spare_quantity}] (best first)
    Returns decision, quantities, a split across depots, a restock suggestion,
    one action sentence and the factual reasons behind it.
    """
    def n(v: int | float) -> str:
        return f"{v:,}"
    if stock is None:
        return {"decision": "insufficient_data", "recommended_quantity": 0, "split": [], "restock_quantity": 0,
                "action": f"{depot_name} has no stock record for this item; choose another depot.", "reasons": []}

    promised = sum(int(x.get("quantity") or 0) for x in ahead)
    free = max(0, stock - promised)
    protect = (urgency or "") not in MAY_USE_SAFETY_STOCK
    usable = max(0, free - min_threshold) if protect else free
    give = min(requested, usable)
    after = stock - promised - give
    shortfall = requested - give

    split: list[dict[str, Any]] = []
    if give > 0:
        split.append({"warehouse_id": None, "warehouse_name": depot_name, "quantity": give})
    remaining = shortfall
    for alt in alternatives:
        if remaining <= 0:
            break
        take = min(remaining, int(alt.get("spare_quantity") or 0))
        if take > 0:
            split.append({"warehouse_id": alt.get("warehouse_id"), "warehouse_name": alt.get("warehouse_name"), "quantity": take})
            remaining -= take
    uncovered = remaining
    restock = max(0, min_threshold - after) + uncovered

    decision = "approve_full" if give >= requested else "approve_partial" if give > 0 else "cannot_fulfil"

    # One action sentence.
    others = [x for x in split if x["warehouse_name"] != depot_name]
    from_others = " and ".join(f"{n(x['quantity'])} from {x['warehouse_name'] or 'another depot'}" for x in others)
    if decision == "approve_full":
        action = f"Approve all {n(requested)} {unit} from {depot_name}."
        if after < min_threshold:
            action = f"Approve all {n(requested)} {unit} from {depot_name}, then restock {n(restock)}: it falls below its safety level."
    elif decision == "approve_partial":
        held = "to protect its safety stock (request is not High/Critical)" if protect and free > usable else "that is all it has free"
        action = f"Approve {n(give)} {unit} from {depot_name} ({held})"
        action += f"; source {from_others}." if from_others else "."
        if uncovered:
            action += f" {n(uncovered)} {unit} cannot be covered by any depot: raise a replenishment."
    else:
        why = "its free stock is promised to earlier requests" if promised and free == 0 else (
            "only safety stock is left" if protect and free > 0 else "it is out of stock")
        action = f"Do not supply from {depot_name} ({why})"
        action += f"; source {from_others} instead." if from_others else "; no other depot has spare stock, raise a replenishment."

    who = ", ".join(f"{x.get('display_id')} ({x.get('urgency')})" for x in ahead[:2]) + (" and more" if len(ahead) > 2 else "")
    reasons = [
        f"{depot_name} holds {n(stock)} {unit}"
        + (f"; {n(promised)} already promised to {who}" if promised else "; no earlier requests compete for it")
        + ".",
        f"Leaves {n(max(after, 0))} {unit} against a safety level of {n(min_threshold)}"
        + (" (below it)." if after < min_threshold else "."),
    ]
    if incident:
        bits = [incident.get("severity"), f"AI priority {incident['ai_priority_score']:.0f}" if incident.get("ai_priority_score") is not None else None,
                f"{n(int(incident['affected_population']))} affected" if incident.get("affected_population") else None]
        reasons.append(f"For {incident.get('display_id') or 'the incident'}: {', '.join(b for b in bits if b)}.")
    return {"decision": decision, "recommended_quantity": give, "available_quantity_free": free, "stock_after": after,
            "split": split, "restock_quantity": restock, "uncovered_quantity": uncovered, "action": action, "reasons": reasons}


def get_request_recommendation(request_id: str, *, explain: bool = False) -> dict[str, Any]:
    """Deterministic allocation plan; the LLM explanation runs only when ``explain``."""
    from app.services.resource.resource_service import _find_request_row

    supabase = require_supabase()
    req = _find_request_row(supabase, request_id)
    if not req:
        raise HTTPException(status_code=404, detail=f"Request {request_id} not found")
    requested = max(0, int(req.get("quantity_requested") or 0))
    if not req.get("warehouse_id"):
        return _recommend_depot(supabase, req, requested)
    rt_id, wh_id = req.get("resource_type_id"), req.get("warehouse_id")

    inv = None
    if rt_id:
        rows = (
            supabase.table("warehouse_inventory").select("stock_level, min_threshold, updated_at")
            .eq("resource_type_id", rt_id).eq("warehouse_id", wh_id).limit(1).execute().data or []
        )
        inv = rows[0] if rows else None
    stock = None if inv is None else int(inv.get("stock_level") or 0)
    threshold = 0 if inv is None else int(inv.get("min_threshold") or 0)

    names = {str(w["id"]): w.get("name") for w in (supabase.table("warehouses").select("id, name").execute().data or [])}
    depot_name = names.get(str(wh_id)) or "the assigned depot"
    unit = "units"
    if rt_id:
        rt = supabase.table("resource_types").select("unit").eq("id", rt_id).limit(1).execute().data or []
        unit = (rt[0].get("unit") if rt else None) or req.get("unit") or "units"

    # Pending requests for the same item and depot that come first in the queue.
    my_rank = URGENCY_RANK.get(req.get("urgency") or "", 9)
    my_time = str(req.get("requested_at") or "")
    ahead = []
    if rt_id:
        for o in (
            supabase.table("resource_requests").select("id, display_id, quantity_requested, urgency, requested_at")
            .eq("resource_type_id", rt_id).eq("warehouse_id", wh_id).eq("status", "Pending Approval").execute().data or []
        ):
            if str(o.get("id")) == str(req.get("id")):
                continue
            rank = URGENCY_RANK.get(o.get("urgency") or "", 9)
            if rank < my_rank or (rank == my_rank and str(o.get("requested_at") or "") < my_time):
                ahead.append({"display_id": o.get("display_id"), "quantity": int(o.get("quantity_requested") or 0), "urgency": o.get("urgency")})

    # Other depots with spare stock above their safety level.
    alternatives: list[dict[str, Any]] = []
    if rt_id:
        for o in supabase.table("warehouse_inventory").select("warehouse_id, stock_level, min_threshold").eq("resource_type_id", rt_id).execute().data or []:
            if str(o.get("warehouse_id")) == str(wh_id):
                continue
            spare = int(o.get("stock_level") or 0) - int(o.get("min_threshold") or 0)
            if spare > 0:
                alternatives.append({"warehouse_id": o.get("warehouse_id"), "warehouse_name": names.get(str(o.get("warehouse_id"))), "spare_quantity": spare})
        alternatives.sort(key=lambda x: (-x["spare_quantity"], str(x["warehouse_id"])))

    incident = None
    if req.get("incident_id"):
        rows = (
            supabase.table("incidents").select("display_id, severity, ai_priority_score, affected_population")
            .eq("id", req["incident_id"]).limit(1).execute().data or []
        )
        incident = rows[0] if rows else None

    plan = plan_allocation(
        requested=requested, urgency=req.get("urgency"), unit=unit, depot_name=depot_name, stock=stock,
        min_threshold=threshold, ahead=ahead, alternatives=alternatives, incident=incident,
    )
    for part in plan["split"]:
        if part["warehouse_id"] is None:
            part["warehouse_id"] = wh_id

    # The plan above is the recommendation. The language model only rewords it,
    # and only when the officer asks (it used to run on every page view, twice).
    facts = {k: plan[k] for k in ("decision", "recommended_quantity", "stock_after", "split", "restock_quantity", "uncovered_quantity")}
    facts.update({"requested": requested, "stock": stock, "safety_level": threshold, "urgency": req.get("urgency"),
                  "requests_ahead": ahead[:3], "incident": incident})
    explanation = _explain("resource request decision", facts, _RequestExplanation) if explain else NOT_REQUESTED
    after = plan.get("stock_after")
    return {
        "request_id": req.get("id"),
        "display_id": req.get("display_id"),
        "status": req.get("status"),
        "decision": plan["decision"],
        "recommended_quantity": plan["recommended_quantity"],
        "requested_quantity": requested,
        "available_quantity": stock,
        "stock_after_recommendation": after,
        "below_threshold_after": None if after is None or inv is None else after < threshold,
        "fulfilment_percent": None if stock is None or requested == 0 else round(100 * plan["recommended_quantity"] / requested),
        "confidence": None,
        "confidence_note": "No probabilistic confidence is produced; fulfilment_percent is the share covered by the assigned depot.",
        "action": plan["action"],
        "reasons": plan["reasons"],
        "split": plan["split"],
        "restock_quantity": plan["restock_quantity"],
        "requests_ahead": ahead,
        "constraints": [
            *(["The assigned depot does not stock this item."] if inv is None else []),
            *([f"Inventory record is older than {setting('STALE_INVENTORY_DAYS')} days."] if inv and _inventory_stale(inv) else []),
        ],
        "alternatives": alternatives[:3],
        "agent_rationale": None,
        "explanation": explanation,
        "advisory_only": True,
        "note": "Recommendation only. Approval by an authorised officer is required and stock is re-checked at approval time.",
        "generated_at": datetime.now(UTC).isoformat(),
    }


def _inventory_stale(inv: dict[str, Any]) -> bool:
    """True when the stock record has no update time or is older than the stale setting."""
    updated = _parse(inv.get("updated_at"))
    return updated is None or datetime.now(UTC) - updated > timedelta(days=setting("STALE_INVENTORY_DAYS"))


def _recommend_depot(supabase: Any, req: dict[str, Any], requested: int) -> dict[str, Any]:
    """A request without a depot: list the depots that stock the item, best first.

    No allocation can be evaluated until a depot is chosen, so the decision is
    ``choose_depot``; the officer picks one when approving.
    """
    rows: list[dict[str, Any]] = []
    if req.get("resource_type_id"):
        rows = (
            supabase.table("warehouse_inventory").select("warehouse_id, stock_level, min_threshold, warehouses(name)")
            .eq("resource_type_id", req["resource_type_id"]).execute().data or []
        )
    options = [
        {
            "warehouse_id": r.get("warehouse_id"),
            "warehouse_name": (r.get("warehouses") or {}).get("name"),
            "spare_quantity": max(0, int(r.get("stock_level") or 0) - int(r.get("min_threshold") or 0)),
            "stock_level": int(r.get("stock_level") or 0),
            "covers_request": int(r.get("stock_level") or 0) >= requested,
        }
        for r in rows
        if int(r.get("stock_level") or 0) > 0
    ]
    options.sort(key=lambda o: (not o["covers_request"], -o["spare_quantity"], str(o["warehouse_id"])))
    return {
        "request_id": req.get("id"),
        "display_id": req.get("display_id"),
        "status": req.get("status"),
        "decision": "choose_depot",
        "recommended_quantity": 0,
        "requested_quantity": requested,
        "available_quantity": None,
        "stock_after_recommendation": None,
        "below_threshold_after": None,
        "fulfilment_percent": None,
        "confidence": None,
        "confidence_note": "No depot is assigned yet, so nothing can be allocated.",
        "constraints": [
            "No depot is assigned to this request — choose one when approving."
            if options else "No depot currently stocks this item."
        ],
        "alternatives": options[:5],
        "agent_rationale": None,
        "explanation": {"status": "unavailable", "reason": "Choose a depot first."},
        "advisory_only": True,
        "note": "Recommendation only. Approval by an authorised officer is required and stock is re-checked at approval time.",
        "generated_at": datetime.now(UTC).isoformat(),
    }


__all__ = ["analyse_inventory", "decide", "get_stock_advisory", "get_request_recommendation"]
