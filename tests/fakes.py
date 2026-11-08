"""In-memory stand-in for the supabase-py client used by unit tests.

Supports the subset of the PostgREST query builder used by the services:
select (with count="exact"), eq, neq, in_, lt, gt, gte, lte, ilike, or_ (ignored), like,
order, limit, range, single, insert, upsert, update, delete, execute — plus storage
upload / create_signed_urls. Joined selects like "*, disaster_types(name)" are
resolved for disaster_types only. Unique constraints can be declared per table
so race/idempotency paths can be exercised.
"""

from __future__ import annotations

import copy
import fnmatch
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass
class Result:
    data: Any
    count: int | None = None


class FakeNotQuery:
    def __init__(self, query: FakeQuery) -> None:
        self.query = query

    def is_(self, column: str, value: Any) -> FakeQuery:
        expected = None if value == "null" else value
        self.query.filters.append(lambda row: row.get(column) != expected)
        return self.query


class FakeQuery:
    @property
    def not_(self) -> FakeNotQuery:
        return FakeNotQuery(self)

    def __init__(self, db: FakeSupabase, table: str) -> None:
        self.db = db
        self.table = table
        self.filters: list[Callable[[dict], bool]] = []
        self.orders: list[tuple[str, bool]] = []
        self._limit: int | None = None
        self._range: tuple[int, int] | None = None
        self.op = "select"
        self.payload: Any = None
        self.count_mode: str | None = None
        self.columns = "*"
        self._single = False

    # --- verbs -------------------------------------------------------------
    def select(self, columns: str = "*", count: str | None = None) -> FakeQuery:
        self.op, self.columns, self.count_mode = "select", columns, count
        return self

    def insert(self, payload: Any) -> FakeQuery:
        self.op, self.payload = "insert", payload
        return self

    def upsert(self, payload: Any, on_conflict: str = "id", ignore_duplicates: bool = False) -> FakeQuery:
        self.op, self.payload, self.conflict = "upsert", payload, on_conflict
        self.ignore_duplicates = ignore_duplicates
        return self

    def update(self, payload: dict) -> FakeQuery:
        self.op, self.payload = "update", payload
        return self

    def delete(self) -> FakeQuery:
        self.op = "delete"
        return self

    # --- filters -----------------------------------------------------------
    def eq(self, col: str, val: Any) -> FakeQuery:
        self.filters.append(lambda r: str(r.get(col)) == str(val) if val is not None else r.get(col) is None)
        return self

    def neq(self, col: str, val: Any) -> FakeQuery:
        self.filters.append(lambda r: str(r.get(col)) != str(val))
        return self

    def in_(self, col: str, vals: list) -> FakeQuery:
        s = {str(v) for v in vals}
        self.filters.append(lambda r: str(r.get(col)) in s)
        return self

    def lt(self, col: str, val: Any) -> FakeQuery:
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def gt(self, col: str, val: Any) -> FakeQuery:
        self.filters.append(lambda r: r.get(col) is not None and r.get(col) > val)
        return self

    def gte(self, col: str, val: Any) -> FakeQuery:
        self.filters.append(lambda r: r.get(col) is not None and r.get(col) >= val)
        return self

    def lte(self, col: str, val: Any) -> FakeQuery:
        self.filters.append(lambda r: r.get(col) is not None and r.get(col) <= val)
        return self

    def ilike(self, col: str, pattern: str) -> FakeQuery:
        pat = pattern.lower().replace("%", "*")
        self.filters.append(lambda r: fnmatch.fnmatch(str(r.get(col) or "").lower(), pat))
        return self

    def like(self, col: str, pattern: str) -> FakeQuery:
        pat = pattern.replace("%", "*")
        self.filters.append(lambda r: fnmatch.fnmatchcase(str(r.get(col) or ""), pat))
        return self

    def or_(self, _expr: str) -> FakeQuery:
        return self

    def order(self, col: str, desc: bool = False) -> FakeQuery:
        self.orders.append((col, desc))
        return self

    def limit(self, n: int) -> FakeQuery:
        self._limit = n
        return self

    def range(self, a: int, b: int) -> FakeQuery:
        self._range = (a, b)
        return self

    def single(self) -> FakeQuery:
        self._single = True
        return self

    # --- execution ---------------------------------------------------------
    def _rows(self) -> list[dict]:
        return [r for r in self.db.tables.setdefault(self.table, []) if all(f(r) for f in self.filters)]

    def _project(self, row: dict) -> dict:
        out = copy.deepcopy(row)
        if "disaster_types(" in self.columns and row.get("disaster_type_id"):
            dt = next((d for d in self.db.tables.get("disaster_types", []) if d["id"] == row["disaster_type_id"]), None)
            out["disaster_types"] = {"name": dt["name"]} if dt else None
        return out

    def execute(self) -> Result:
        self.db.calls.append((self.table, self.op))
        if self.op == "select":
            rows = self._rows()
            total = len(rows)
            for col, desc in reversed(self.orders):
                rows.sort(key=lambda r: (r.get(col) is None, str(r.get(col)) if r.get(col) is not None else ""), reverse=desc)
            if self._range:
                rows = rows[self._range[0]: self._range[1] + 1]
            if self._limit is not None:
                rows = rows[: self._limit]
            data = [self._project(r) for r in rows]
            if self._single:
                return Result(data[0] if data else None, total)
            return Result(data, total if self.count_mode else None)
        if self.op == "insert":
            items = self.payload if isinstance(self.payload, list) else [self.payload]
            created = []
            for item in items:
                row = copy.deepcopy(item)
                row.setdefault("id", str(uuid.uuid4()))
                row.setdefault("created_at", self.db.now())
                for check in self.db.unique.get(self.table, []):
                    check(self.db.tables.setdefault(self.table, []), row)
                self.db.tables.setdefault(self.table, []).append(row)
                created.append(copy.deepcopy(row))
            return Result(created)
        if self.op == "upsert":
            table = self.db.tables.setdefault(self.table, [])
            out = []
            for item in self.payload if isinstance(self.payload, list) else [self.payload]:
                columns = self.conflict.split(",")
                hit = next(
                    (r for r in table if all(str(r.get(c)) == str(item.get(c)) for c in columns)),
                    None,
                )
                if hit:
                    if self.ignore_duplicates:
                        continue
                    hit.update(copy.deepcopy(item))
                else:
                    hit = copy.deepcopy(item)
                    table.append(hit)
                out.append(copy.deepcopy(hit))
            return Result(out)
        if self.op == "update":
            rows = self._rows()
            for r in rows:
                r.update(copy.deepcopy(self.payload))
            return Result([copy.deepcopy(r) for r in rows])
        if self.op == "delete":
            rows = self._rows()
            self.db.tables[self.table] = [r for r in self.db.tables[self.table] if r not in rows]
            return Result(rows)
        raise AssertionError(self.op)


class FakeBucket:
    def __init__(self, store: dict, name: str, fail: bool = False) -> None:
        self.store, self.name, self.fail = store, name, fail

    def upload(self, path: str, file: bytes, file_options: dict | None = None) -> dict:
        if self.fail:
            raise RuntimeError("storage down")
        self.store[(self.name, path)] = file
        return {"path": path}

    def download(self, path: str) -> bytes:
        if self.fail or (self.name, path) not in self.store:
            raise RuntimeError("object not found")
        return self.store[(self.name, path)]

    def create_signed_urls(self, paths: list[str], expires_in: int, options: Any = None) -> list[dict]:
        return [
            {"path": p, "signedURL": f"https://signed.example/{self.name}/{p}?exp={expires_in}"}
            for p in paths if (self.name, p) in self.store
        ]


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict = {}
        self.fail = False

    def from_(self, name: str) -> FakeBucket:
        return FakeBucket(self.objects, name, self.fail)


class FakeSupabase:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict]] = {}
        self.unique: dict[str, list[Callable[[list, dict], None]]] = {}
        self.storage = FakeStorage()
        self.calls: list[tuple[str, str]] = []
        self._tick = 0

    def now(self) -> str:
        from datetime import UTC, datetime, timedelta

        self._tick += 1
        return (datetime.now(UTC) + timedelta(microseconds=self._tick)).isoformat()

    def table(self, name: str) -> FakeQuery:
        return FakeQuery(self, name)

    def rpc(self, name: str, params: dict) -> Any:  # overridden by tests when needed
        raise NotImplementedError(name)


def assessment_unique_checks(db: FakeSupabase) -> None:
    """Emulate uq_assessment_one_active_per_incident + idempotency uniqueness."""

    def one_active(rows: list, new: dict) -> None:
        if new.get("status") in ("queued", "processing"):
            for r in rows:
                if r["incident_id"] == new["incident_id"] and r.get("status") in ("queued", "processing"):
                    raise RuntimeError("duplicate key value violates unique constraint uq_assessment_one_active_per_incident")

    def idem(rows: list, new: dict) -> None:
        key = new.get("idempotency_key")
        if key:
            for r in rows:
                if r["incident_id"] == new["incident_id"] and r.get("idempotency_key") == key:
                    raise RuntimeError("duplicate key uq_assessment_idempotency")

    db.unique.setdefault("incident_assessments", []).extend([one_active, idem])
