"""Server-side pagination helpers for Supabase/PostgREST list queries.

Usage::

    def build(q):            # apply the SAME filters to count and data queries
        return q.eq("status", "Active")

    rows, total = paginate(supabase, "users", "*", build, order=[("created_at", True), ("id", True)],
                           limit=25, offset=0)

Ordering must end with a unique column (``id``) so pages are stable and no row
is skipped or duplicated between pages.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.models.common.common import MAX_PAGE_LIMIT


def clamp_window(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(int(limit), MAX_PAGE_LIMIT)), max(0, int(offset))


def paginate(
    supabase: Any,
    table: str,
    columns: str,
    build: Callable[[Any], Any],
    *,
    order: list[tuple[str, bool]],
    limit: int,
    offset: int,
    count_columns: str = "id",
) -> tuple[list[dict[str, Any]], int]:
    """Return (rows, total) for one page. Two queries: exact count, then window.

    ``count_columns`` must include any ``!inner`` embed the filters refer to,
    otherwise the count would ignore those filters.
    """
    limit, offset = clamp_window(limit, offset)
    count_res = build(supabase.table(table).select(count_columns, count="exact")).limit(1).execute()
    total = int(getattr(count_res, "count", None) or 0)
    if offset >= total:
        return [], total
    q = build(supabase.table(table).select(columns))
    for column, desc in order:
        q = q.order(column, desc=desc)
    res = q.range(offset, offset + limit - 1).execute()
    return list(res.data or []), total


def search_term(raw: str | None) -> str | None:
    """Make free text safe inside a PostgREST ``or=(...)`` expression.

    Commas, parentheses, asterisks and percent signs are structural in that
    syntax, so they are replaced by spaces. Returns None for an empty term.
    """
    if not raw:
        return None
    term = raw
    for ch in ",()*%":
        term = term.replace(ch, " ")
    term = " ".join(term.split())[:100]
    return term or None


def slice_page(items: list[Any], limit: int, offset: int) -> tuple[list[Any], int]:
    """In-memory window for already-ordered, already-filtered small collections."""
    limit, offset = clamp_window(limit, offset)
    return items[offset: offset + limit], len(items)


__all__ = ["clamp_window", "paginate", "search_term", "slice_page"]
