"""Readings uploaded by flood sensor nodes."""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.core.logger import logger
from app.models.iot import RelayedSos, SensorReadingsUpload
from app.services.base import MYR_TIMEZONE, get_myr_now, require_supabase
from app.services.mobile.assistance_service import create_assistance_request


def save_readings(upload: SensorReadingsUpload) -> Dict[str, int]:
    """Store a batch once only. A node has no clock, so each reading's time comes
    from how long before this upload it was taken (MYR)."""
    supabase = require_supabase()
    now = get_myr_now()
    rows = [
        {
            "node_id": upload.node_id,
            "boot_id": upload.boot_id,
            "seq": reading.seq,
            "uptime_s": reading.uptime_s,
            "level_mm": reading.level_mm,
            "status": reading.status,
            "recorded_at": (now - timedelta(seconds=upload.uptime_s - reading.uptime_s)).isoformat(),
            "received_at": now.isoformat(),
        }
        for reading in upload.readings
    ]
    latest = upload.readings[-1]
    try:
        supabase.table("iot_nodes").upsert(
            {
                "node_id": upload.node_id,
                "last_seen_at": now.isoformat(),
                "last_level_mm": latest.level_mm,
                "last_status": latest.status,
            },
            on_conflict="node_id",
        ).execute()
        # A retry after a lost response keeps the first copy and its times.
        supabase.table("sensor_readings").upsert(
            rows, on_conflict="node_id,boot_id,seq", ignore_duplicates=True
        ).execute()
    except Exception:
        logger.exception("Sensor readings could not be saved")
        raise HTTPException(status_code=503, detail="Sensor readings are temporarily unavailable")
    return {"accepted": len(rows)}


def relay_sos(relayed: RelayedSos) -> Dict[str, str]:
    """File an SOS a sensor passed on, as an ordinary request with no account."""
    created = create_assistance_request(relayed.request)
    logger.info(f"SOS {created['display_id']} relayed by sensor node {relayed.node_id}")
    return {"reference": created["display_id"]}


def _in_myr(value: Optional[str]) -> Optional[str]:
    return datetime.fromisoformat(value).astimezone(MYR_TIMEZONE).isoformat() if value else None


def list_nodes() -> List[Dict[str, Any]]:
    """Every node with its latest state, with times in MYR."""
    supabase = require_supabase()
    try:
        result = (
            supabase.table("iot_nodes")
            .select("node_id, name, last_seen_at, last_level_mm, last_status")
            .order("node_id")
            .execute()
        )
    except Exception:
        logger.exception("Sensor nodes could not be loaded")
        raise HTTPException(status_code=503, detail="Sensor readings are temporarily unavailable")
    return [{**row, "last_seen_at": _in_myr(row.get("last_seen_at"))} for row in result.data or []]


def list_readings(node_id: int, limit: int) -> List[Dict[str, Any]]:
    """A node's readings, newest first, with times in MYR."""
    supabase = require_supabase()
    try:
        result = (
            supabase.table("sensor_readings")
            .select("seq, level_mm, status, recorded_at")
            .eq("node_id", node_id)
            .order("recorded_at", desc=True)
            .limit(limit)
            .execute()
        )
    except Exception:
        logger.exception("Sensor readings could not be loaded")
        raise HTTPException(status_code=503, detail="Sensor readings are temporarily unavailable")
    return [{**row, "recorded_at": _in_myr(row["recorded_at"])} for row in result.data or []]
