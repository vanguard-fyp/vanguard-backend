"""Service layer, grouped into domain subpackages.

Service modules live under app/services/<domain>/<name>_service.py. For
backward compatibility each is also registered under its historical flat path
(app.services.<name>_service) via sys.modules aliases, so both
`from app.services import x_service` and `from app.services.x_service import fn`
keep resolving.
"""

import importlib
import sys
from typing import TYPE_CHECKING

from app.services.base import require_supabase

if TYPE_CHECKING:
    from app.services.incident import map_poi_service, incident_service
    from app.services.mission import rescue_team_service, mission_service, capacity_service
    from app.services.resource import resource_service
    from app.services.warehouse import warehouse_service
    from app.services.announcement import announcement_service
    from app.services.notification import notification_service
    from app.services.analytics import analytics_service
    from app.services.user import user_service
    from app.services.auth import auth_service
    from app.services.mobile import (
        evacuation_service,
        assistance_service,
        facility_service,
        device_token_service,
        mobile_service,
    )
    from app.services.gdacs import gdacs_service
    from app.services.copilot import copilot_service
    from app.services.export import export_service
    from app.services.geo import administrative_area_service

# Historical flat module name -> domain subpackage that now contains it.
_MODULE_DOMAIN = {
    "map_poi_service": "incident",
    "incident_service": "incident",
    "rescue_team_service": "mission",
    "mission_service": "mission",
    "capacity_service": "mission",
    "resource_service": "resource",
    "warehouse_service": "warehouse",
    "announcement_service": "announcement",
    "notification_service": "notification",
    "analytics_service": "analytics",
    "user_service": "user",
    "auth_service": "auth",
    "evacuation_service": "mobile",
    "assistance_service": "mobile",
    "facility_service": "mobile",
    "device_token_service": "mobile",
    "mobile_service": "mobile",
    "gdacs_service": "gdacs",
    "copilot_service": "copilot",
    "export_service": "export",
    "administrative_area_service": "geo",
}

for _name, _dom in _MODULE_DOMAIN.items():
    _mod = importlib.import_module(f"app.services.{_dom}.{_name}")
    sys.modules[f"app.services.{_name}"] = _mod
    globals()[_name] = _mod

__all__ = ["require_supabase", *list(_MODULE_DOMAIN.keys())]
