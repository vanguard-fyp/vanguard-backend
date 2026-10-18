"""LangGraph checkpointer provisioning for the agent layer (Req 15.1, 15.2).

`get_checkpointer()` returns a LangGraph ``BaseCheckpointSaver``. It prefers a
Postgres-backed saver (``langgraph.checkpoint.postgres.PostgresSaver``) so graph
runs are resumable across process restarts, but only when a Postgres DSN is
actually configured. The rest of the application talks to Supabase over its REST
API and does **not** necessarily expose a direct Postgres connection string, so
when no DSN is available — or the Postgres saver cannot be constructed for any
reason — this falls back to the in-process
``langgraph.checkpoint.memory.MemorySaver`` and logs a clear warning that
resumability is lost across restarts (Req 15.3).

Construction is lazy and cached: importing this module performs no database
connection, and the Postgres connection (if any) is opened on the first call to
``get_checkpointer()``.
"""

from __future__ import annotations

import os
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

from app.core.logger import logger

# Environment variables inspected, in priority order, for a direct Postgres DSN.
# AGENT_CHECKPOINT_DSN is the agent-specific override; DATABASE_URL is the common
# convention many Postgres tools already use.
_DSN_ENV_VARS = ("AGENT_CHECKPOINT_DSN", "DATABASE_URL")

# Cached checkpointer so repeated calls reuse a single saver (and, for Postgres,
# a single open connection) instead of reconnecting on every graph run.
_checkpointer: BaseCheckpointSaver[Any] | None = None


def _resolve_dsn() -> str | None:
    """Return a configured Postgres DSN, or ``None`` if none is set."""
    for var in _DSN_ENV_VARS:
        value = os.environ.get(var)
        if value and value.strip():
            return value.strip()
    return None


def _redact_pool_record(record: object) -> bool:
    """Logging filter: replace psycopg_pool messages with a credential-free one."""
    msg = getattr(record, "msg", "")
    if isinstance(msg, str) and ("connect" in msg or "host" in msg):
        record.msg = "Agent checkpointer pool: database connection problem (details hidden)"  # type: ignore[attr-defined]
        record.args = ()  # type: ignore[attr-defined]
    return True


def _build_postgres_checkpointer(dsn: str) -> BaseCheckpointSaver[Any]:
    """Open and provision a Postgres-backed checkpointer.

    Uses a small connection pool (not one shared connection): FastAPI serves
    requests on several threads, and two AI calls at once must not share a
    connection. ``autocommit`` + ``prepare_threshold=0`` are what LangGraph's
    saver needs and keep it compatible with Supabase's pooler (Supavisor).
    The pool stays open for the process lifetime (cached singleton);
    ``setup()`` creates the checkpoint tables if needed.
    """
    import logging

    import psycopg
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg import Connection
    from psycopg_pool import ConnectionPool

    # Fail fast on a bad DSN instead of letting the pool retry in the
    # background (each retry would log, and delay the first AI request).
    with psycopg.connect(dsn, connect_timeout=8):
        pass

    # psycopg_pool logs its own connection errors, which can echo the DSN
    # (host/user, or a mis-encoded password). Keep its messages generic.
    logging.getLogger("psycopg.pool").addFilter(_redact_pool_record)

    # The Supabase pooler closes connections that sit idle, and the pool would
    # otherwise hand that dead connection to the next request ("server closed
    # the connection unexpectedly"). So: test each connection on checkout
    # (replaced transparently if dead), send TCP keepalives, and recycle
    # connections before the pooler drops them.
    pool: ConnectionPool[Connection[dict[str, Any]]] = ConnectionPool(
        conninfo=dsn,
        min_size=1,
        max_size=5,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
        },
        check=ConnectionPool.check_connection,
        max_idle=120,
        max_lifetime=600,
        open=True,
        timeout=15,
    )
    saver = PostgresSaver(pool)
    saver.setup()
    # Close the pool's worker threads cleanly when the process exits.
    import atexit

    atexit.register(pool.close)
    return saver


def get_checkpointer() -> BaseCheckpointSaver[Any]:
    """Return the agent LangGraph checkpointer (cached singleton).

    Prefers a Postgres-backed saver when a DSN is configured; otherwise falls
    back to an in-process ``MemorySaver``. Never raises on misconfiguration —
    the memory fallback always succeeds so graph execution is never blocked.
    """
    global _checkpointer
    if _checkpointer is not None:
        return _checkpointer

    dsn = _resolve_dsn()
    if dsn:
        try:
            _checkpointer = _build_postgres_checkpointer(dsn)
            logger.info(
                "Agent checkpointer: using Postgres-backed PostgresSaver "
                "(resumable across restarts)."
            )
            return _checkpointer
        except Exception as exc:  # noqa: BLE001 - degrade gracefully, never block
            # Driver errors can echo parts of the DSN (host, user, even the
            # password when it was not URL-encoded), so only the type is logged.
            logger.warning(
                "Agent checkpointer: Postgres DSN configured but PostgresSaver "
                "could not be provisioned (%s; check the DSN, and URL-encode "
                "special characters in the password, e.g. '@' as %%40); falling "
                "back to in-process MemorySaver. Resumability is LOST across "
                "process restarts.",
                type(exc).__name__,
            )
    else:
        logger.warning(
            "Agent checkpointer: no Postgres DSN configured (set "
            "AGENT_CHECKPOINT_DSN or DATABASE_URL to enable). Falling back to "
            "in-process MemorySaver. Resumability is LOST across process "
            "restarts."
        )

    _checkpointer = MemorySaver()
    return _checkpointer


__all__ = ["get_checkpointer"]
