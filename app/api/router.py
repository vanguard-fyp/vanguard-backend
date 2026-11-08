from fastapi import APIRouter

from app.api.v1.auth import auth
from app.api.v1.agent import agents
from app.api.v1.copilot import copilot
from app.api.v1.incident import incidents
from app.api.v1.mission import missions
from app.api.v1.resource import resources
from app.api.v1.warehouse import warehouses
from app.api.v1.announcement import announcements
from app.api.v1.analytics import analytics
from app.api.v1.user import users
from app.api.v1.notification import notifications
from app.api.v1.mobile import emergency_contacts, overpass
from app.api.v1.intelligence import intelligence
from app.api.v1.geo import geo
from app.api.v1.system import settings as system_settings
from app.api.v1.iot import sensors

api_router = APIRouter(prefix="/v1")
api_router.include_router(auth.router)
api_router.include_router(agents.router)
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
api_router.include_router(intelligence.router)
api_router.include_router(geo.router)
api_router.include_router(system_settings.router)
api_router.include_router(sensors.router)
