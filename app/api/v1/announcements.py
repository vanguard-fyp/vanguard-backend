from typing import List
from fastapi import APIRouter, status

from app.models.announcement import AnnouncementCreate, AnnouncementResponse, AnnouncementUpdate
from app.services import announcement_service

router = APIRouter(prefix="/announcements", tags=["Public Communication & Broadcast Alerts"])


@router.get("", response_model=List[AnnouncementResponse])
def list_announcements() -> List[AnnouncementResponse]:
    """Retrieve all published disaster alerts, evacuation orders, and safety broadcasts."""
    announcements = announcement_service.list_announcements()
    return [AnnouncementResponse.model_validate(ann) for ann in announcements]


@router.post("", response_model=AnnouncementResponse, status_code=status.HTTP_201_CREATED)
def create_announcement(payload: AnnouncementCreate) -> AnnouncementResponse:
    """Publish an official emergency instruction or broadcast alert across public channels."""
    created = announcement_service.create_announcement(payload)
    return AnnouncementResponse.model_validate(created)


@router.patch("/{announcement_id}", response_model=AnnouncementResponse)
def update_announcement(announcement_id: str, payload: AnnouncementUpdate) -> AnnouncementResponse:
    """Update announcement details or toggle active status."""
    updated = announcement_service.update_announcement(announcement_id, payload)
    return AnnouncementResponse.model_validate(updated)


@router.delete("/{announcement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_announcement(announcement_id: str) -> None:
    """Delete or withdraw an official public announcement."""
    announcement_service.delete_announcement(announcement_id)
    return None
