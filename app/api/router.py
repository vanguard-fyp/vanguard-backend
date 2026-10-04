from fastapi import APIRouter

from app.api.v1 import (
    analytics,
    announcements,
    auth,
    copilot,
    emergency_contacts,
    incidents,
    missions,
    notifications,
    overpass,
    resources,
    users,
    warehouses,
)

api_router = APIRouter(prefix="/v1")
api_router.include_router(auth.router)
api_router.include_router(copilot.router)
api_router.include_router(incidents.router)
api_router.include_router(missions.router)
api_router.include_router(resources.router)
api_router.include_router(warehouses.router)
api_router.include_router(announcements.router)
api_router.include_router(analytics.router)
api_router.include_router(users.router)
api_router.include_router(notifications.router)
api_router.include_router(emergency_contacts.router)
api_router.include_router(overpass.router)
