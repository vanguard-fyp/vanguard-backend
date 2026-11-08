import hashlib
import hmac
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import ValidationError

from app.core.config import settings
from app.core.security import require_permission
from app.models.iot import RelayedSos, SensorReadingsUpload
from app.services.iot import sensor_service

router = APIRouter(prefix="/iot", tags=["IoT Sensors"])


async def _signed_body(request: Request) -> bytes:
    """The raw body, once its X-Node-Signature (hex HMAC-SHA256) proves it came from a node."""
    if not settings.IOT_UPLOAD_KEY:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Sensor uploads are not set up")
    body = await request.body()
    expected = hmac.new(settings.IOT_UPLOAD_KEY.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, request.headers.get("X-Node-Signature", "")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid node signature")
    return body


@router.post("/readings", response_model=Dict[str, int])
def upload_readings(body: bytes = Depends(_signed_body)) -> Dict[str, int]:
    """Batch upload from a flood sensor node. Safe to retry."""
    try:
        upload = SensorReadingsUpload.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_url=False, include_context=False))
    return sensor_service.save_readings(upload)


@router.post("/sos", response_model=Dict[str, str])
def relay_sos(body: bytes = Depends(_signed_body)) -> Dict[str, str]:
    """An SOS a sensor passed on from a phone with no internet. Safe to retry."""
    try:
        relayed = RelayedSos.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_url=False, include_context=False))
    return sensor_service.relay_sos(relayed)


@router.get("/nodes", response_model=List[Dict[str, Any]])
def get_nodes(
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> List[Dict[str, Any]]:
    """Every node with its latest state, for officers."""
    return sensor_service.list_nodes()


@router.get("/nodes/{node_id}/readings", response_model=List[Dict[str, Any]])
def get_node_readings(
    node_id: int,
    limit: int = Query(default=200, ge=1, le=1000),
    current_user: Dict[str, Any] = Depends(require_permission("VIEW_ALL")),
) -> List[Dict[str, Any]]:
    """A node's readings, newest first, for officers."""
    return sensor_service.list_readings(node_id, limit)
