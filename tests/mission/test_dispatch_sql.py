"""Integration tests for the atomic dispatch functions against a real PostgreSQL.

Run with a disposable database (schema is created from supabase/refine-schema.sql
+ the 20261010 migration):

    PG_TEST_ADMIN_DSN="postgresql://postgres@/postgres?host=/tmp/pg&port=5433" pytest tests/mission/test_dispatch_sql.py

Skipped automatically when PG_TEST_ADMIN_DSN is not set.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from pathlib import Path

import pytest

ADMIN_DSN = os.environ.get("PG_TEST_ADMIN_DSN")
pytestmark = pytest.mark.skipif(not ADMIN_DSN, reason="PG_TEST_ADMIN_DSN not set")

ROOT = Path(__file__).resolve().parents[2]
DB = "vanguard_dispatch_test"


def _dsn(db: str) -> str:
    from psycopg.conninfo import make_conninfo

    return make_conninfo(ADMIN_DSN, dbname=db)  # type: ignore[arg-type]


@pytest.fixture(scope="module")
def conn_factory():
    psycopg = pytest.importorskip("psycopg")
    from psycopg.conninfo import conninfo_to_dict

    target = conninfo_to_dict(ADMIN_DSN)
    assert target.get("host") in {"127.0.0.1", "localhost", "/tmp/pg"}, "SQL tests require an explicitly local disposable database"
    if target.get("host") != "/tmp/pg":
        assert target.get("port") == "54322", "TCP SQL tests are restricted to isolated local Supabase port 54322"
    with psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {DB}")
        admin.execute(f"CREATE DATABASE {DB}")
    bootstrap = """
    DO $$ BEGIN CREATE ROLE anon; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
    DO $$ BEGIN CREATE ROLE authenticated; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
    DO $$ BEGIN CREATE ROLE service_role; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
    CREATE SCHEMA IF NOT EXISTS storage;
    CREATE SCHEMA IF NOT EXISTS auth;
    CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS
    $$ SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
    CREATE TABLE IF NOT EXISTS storage.buckets(id text primary key, name text, public bool);
    CREATE TABLE IF NOT EXISTS storage.objects(id uuid default gen_random_uuid(), bucket_id text, name text);
    """
    with psycopg.connect(_dsn(DB), autocommit=True) as c:
        c.execute(bootstrap)
        schema = (ROOT / "supabase/refine-schema.sql").read_text()
        # Only the DDL up to the realtime publication section is needed.
        cut = schema.find("supabase_realtime")
        cut = schema.rfind("\n", 0, schema.rfind("--", 0, cut)) if cut > 0 else len(schema)
        c.execute(schema[:cut])
        c.execute((ROOT / "supabase/migrations/20261010_ai_pipeline_dispatch_media.sql").read_text())
        c.execute((ROOT / "supabase/migrations/20261023_drop_mission_source_assessment.sql").read_text())

    def factory(autocommit: bool = True):
        return psycopg.connect(_dsn(DB), autocommit=autocommit)

    yield factory


@pytest.fixture()
def world(conn_factory):
    ids = {k: str(uuid.uuid4()) for k in ("dt", "user", "incident", "team_a", "team_b", "team_off")}
    with conn_factory() as c:
        c.execute("TRUNCATE incident_logs, mission_assignments, missions, incident_assessments, incidents, rescue_teams, users, disaster_types CASCADE")
        c.execute("INSERT INTO disaster_types(id, display_id, name) VALUES (%s,'DT-1','Flood')", (ids["dt"],))
        c.execute("INSERT INTO users(id, name, email, role) VALUES (%s,'Officer A','a@x.my','Disaster Management Officer')", (ids["user"],))
        c.execute(
            """INSERT INTO incidents(id, display_id, title, disaster_type_id, location, state, district, lat, lng,
               occurred_at, source, status, description) VALUES (%s,'INC-T-1','Flood',%s,'KB','Kelantan','Kota Bharu',
               6.1,102.2,NOW(),'APM','Verified','x')""", (ids["incident"], ids["dt"]))
        for key, disp, n, st in (("team_a", "T-A", 12, "Available"), ("team_b", "T-B", 8, "Available"), ("team_off", "T-O", 5, "Off Duty")):
            c.execute(
                """INSERT INTO rescue_teams(id, display_id, name, agency, personnel_count, current_location, lat, lng,
                   status, contact_number, commander) VALUES (%s,%s,%s,'BOMBA',%s,'KB',6.1,102.2,%s,'1','C')""",
                (ids[key], disp, disp, n, st))
    return ids


def _payload(ids, teams, key=None):
    import json

    return json.dumps({
        "title": "Rescue", "incident_id": ids["incident"], "priority": "High", "objective": "Evacuate",
        "estimated_completion": "2030-01-01T00:00:00Z", "approver_id": ids["user"],
        "approver_name": "Officer A", "approver_role": "Disaster Management Officer",
        "idempotency_key": key, "teams": teams,
    })


def _dispatch(conn_factory, ids, teams, key=None):
    with conn_factory() as c:
        return c.execute("SELECT dispatch_mission(%s::jsonb)", (_payload(ids, teams, key),)).fetchone()[0]


def test_multi_team_dispatch_records_each_team(conn_factory, world):
    res = _dispatch(conn_factory, world, [
        {"team_id": world["team_a"], "personnel": 5, "source": "ai"},
        {"team_id": world["team_b"], "personnel": 3, "source": "officer"},
    ])
    with conn_factory() as c:
        rows = c.execute("SELECT team_id::text, assigned_personnel, selection_source, approved_by_user_id::text, status "
                         "FROM mission_assignments WHERE mission_id=%s ORDER BY assigned_personnel DESC",
                         (res["mission_id"],)).fetchall()
        assert rows == [(world["team_a"], 5, "ai", world["user"], "Assigned"),
                        (world["team_b"], 3, "officer", world["user"], "Assigned")]
        assert c.execute("SELECT status FROM incidents WHERE id=%s", (world["incident"],)).fetchone()[0] == "Responding"
        m = c.execute("SELECT approved_by_user_id::text, display_id FROM missions WHERE id=%s", (res["mission_id"],)).fetchone()
        assert m[0] == world["user"] and m[1].startswith("MIS-")
        assert c.execute("SELECT count(*) FROM incident_logs WHERE incident_id=%s AND actor_user_id=%s",
                         (world["incident"], world["user"])).fetchone()[0] == 2


def test_adding_second_team_does_not_touch_first(conn_factory, world):
    res = _dispatch(conn_factory, world, [{"team_id": world["team_a"], "personnel": 4, "source": "ai"}])
    with conn_factory() as c:
        before = c.execute("SELECT id, assigned_personnel, assigned_at FROM mission_assignments WHERE team_id=%s",
                           (world["team_a"],)).fetchone()
        c.execute("SELECT commit_team_assignments(%s, %s::jsonb, %s, 'Officer A', 'DMO')",
                  (res["mission_id"], f'[{{"team_id":"{world["team_b"]}","personnel":6,"source":"officer"}}]', world["user"]))
        after = c.execute("SELECT id, assigned_personnel, assigned_at FROM mission_assignments WHERE team_id=%s",
                          (world["team_a"],)).fetchone()
        assert before == after
        assert c.execute("SELECT count(*) FROM mission_assignments WHERE mission_id=%s", (res["mission_id"],)).fetchone()[0] == 2


def test_insufficient_capacity_rolls_back_everything(conn_factory, world):
    _dispatch(conn_factory, world, [{"team_id": world["team_a"], "personnel": 10, "source": "ai"}])
    import psycopg

    with pytest.raises(psycopg.errors.RaiseException, match="DISPATCH_INSUFFICIENT_CAPACITY"):
        _dispatch(conn_factory, world, [
            {"team_id": world["team_b"], "personnel": 2, "source": "officer"},
            {"team_id": world["team_a"], "personnel": 3, "source": "ai"},  # only 2 left
        ])
    with conn_factory() as c:
        assert c.execute("SELECT count(*) FROM missions").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM mission_assignments WHERE team_id=%s", (world["team_b"],)).fetchone()[0] == 0
        assert c.execute("SELECT status FROM rescue_teams WHERE id=%s", (world["team_b"],)).fetchone()[0] == "Available"


@pytest.mark.parametrize("bad, code", [
    ([{"team_id": "TEAM_OFF", "personnel": 1, "source": "officer"}], "DISPATCH_TEAM_INELIGIBLE"),
    ([{"team_id": "TEAM_A", "personnel": 0, "source": "officer"}], "DISPATCH_INVALID_PERSONNEL"),
    ([{"team_id": "TEAM_A", "personnel": 1, "source": "robot"}], "DISPATCH_INVALID_SOURCE"),
    ([{"team_id": "TEAM_A", "personnel": 1, "source": "ai"}, {"team_id": "TEAM_A", "personnel": 1, "source": "ai"}], "DISPATCH_DUPLICATE_TEAM"),
    ([], "DISPATCH_NO_TEAMS"),
])
def test_invalid_dispatch_rejected(conn_factory, world, bad, code):
    import psycopg

    teams = [{**t, "team_id": world["team_off"] if t["team_id"] == "TEAM_OFF" else world["team_a"]} for t in bad]
    with pytest.raises(psycopg.errors.Error, match=code):
        _dispatch(conn_factory, world, teams)
    with conn_factory() as c:
        assert c.execute("SELECT count(*) FROM missions").fetchone()[0] == 0


def test_dispatch_without_approver_rejected(conn_factory, world):
    import json

    import psycopg

    payload = json.loads(_payload(world, [{"team_id": world["team_a"], "personnel": 1, "source": "ai"}]))
    payload["approver_id"] = None
    with pytest.raises(psycopg.errors.Error):
        with conn_factory() as c:
            c.execute("SELECT dispatch_mission(%s::jsonb)", (json.dumps(payload),))
    with conn_factory() as c:
        assert c.execute("SELECT count(*) FROM missions").fetchone()[0] == 0


def test_idempotent_replay(conn_factory, world):
    t = [{"team_id": world["team_a"], "personnel": 2, "source": "ai"}]
    first = _dispatch(conn_factory, world, t, key="dispatch-1")
    second = _dispatch(conn_factory, world, t, key="dispatch-1")
    assert second["replayed"] is True and second["mission_id"] == first["mission_id"]
    with conn_factory() as c:
        assert c.execute("SELECT count(*) FROM mission_assignments").fetchone()[0] == 1


def test_concurrent_dispatch_cannot_overcommit(conn_factory, world):
    """Two officers dispatch 8 of team A's 12 people at the same time: one must fail."""
    results: dict[str, object] = {}

    c1 = conn_factory(autocommit=False)
    c1.execute("SELECT dispatch_mission(%s::jsonb)", (_payload(world, [{"team_id": world["team_a"], "personnel": 8, "source": "ai"}]),))
    # c1 holds the team lock (uncommitted). Start the competing dispatch.

    def second():
        try:
            results["second"] = _dispatch(conn_factory, world, [{"team_id": world["team_a"], "personnel": 8, "source": "officer"}])
        except Exception as exc:  # noqa: BLE001
            results["second"] = exc

    t = threading.Thread(target=second)
    t.start()
    time.sleep(0.5)
    assert t.is_alive(), "second dispatch must wait on the team row lock"
    c1.commit()
    c1.close()
    t.join(10)
    assert isinstance(results["second"], Exception)
    assert "DISPATCH_INSUFFICIENT_CAPACITY" in str(results["second"])
    with conn_factory() as c:
        assert c.execute("SELECT coalesce(sum(assigned_personnel),0) FROM mission_assignments WHERE team_id=%s",
                         (world["team_a"],)).fetchone()[0] == 8


def test_sql_and_python_capacity_rules_agree(conn_factory, world):
    from app.services.mission.capacity_service import compute_team_capacity

    _dispatch(conn_factory, world, [{"team_id": world["team_a"], "personnel": 5, "source": "ai"}])
    m2 = _dispatch(conn_factory, world, [{"team_id": world["team_a"], "personnel": 4, "source": "officer"}])
    with conn_factory() as c:
        c.execute("UPDATE missions SET status='Completed' WHERE id=%s", (m2["mission_id"],))
        teams = [dict(zip(("id", "personnel_count", "status", "is_active"), (str(r[0]), r[1], r[2], r[3])))
                 for r in c.execute("SELECT id, personnel_count, status, is_active FROM rescue_teams").fetchall()]
        assigns = [dict(zip(("team_id", "mission_id", "status", "assigned_personnel"), (str(r[0]), str(r[1]), r[2], r[3])))
                   for r in c.execute("SELECT team_id, mission_id, status, assigned_personnel FROM mission_assignments").fetchall()]
        statuses = {str(r[0]): r[1] for r in c.execute("SELECT id, status FROM missions").fetchall()}
    cap = compute_team_capacity(teams, assigns, statuses)
    assert cap[world["team_a"]]["available_personnel"] == 7  # 12 - 5 (the completed mission no longer counts)
    # The SQL rule must allow exactly 7 more and reject 8.
    import psycopg

    with pytest.raises(psycopg.errors.Error, match="DISPATCH_INSUFFICIENT_CAPACITY"):
        _dispatch(conn_factory, world, [{"team_id": world["team_a"], "personnel": 8, "source": "ai"}])
    _dispatch(conn_factory, world, [{"team_id": world["team_a"], "personnel": 7, "source": "ai"}])
    assert cap[world["team_off"]]["eligible"] is False and cap[world["team_off"]]["available_personnel"] == 0
