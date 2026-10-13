from typing import Literal

# -------------------------------------------------------------
# Common Enums / Literal Types
# -------------------------------------------------------------
# Only the roles that exist in the schema CHECK constraint are kept.
# Rescue Coordinator, Resource Manager, and Government Administrator
# were removed from the system.
UserRole = Literal[
    "NADMA Lead Officer",
    "Disaster Management Officer",
    "Citizen Reporter",
    "System / Sensor Bot",
]

DisasterType = Literal[
    "Flood",
    "Landslide",
    "Flash Flood",
    "Forest Fire",
    "Severe Storm",
    "Haze",
    "Earthquake",
    "Industrial Accident",
    "Drought",
    "Building Collapse",
    "Other",
]

SeverityLevel = Literal["Critical", "High", "Medium", "Low"]
DisasterLevel = Literal["Level 1: District", "Level 2: State", "Level 3: Federal"]
IncidentStatus = Literal["Unverified", "Verified", "Responding", "Resolved", "Rejected", "Archived"]
TeamStatus = Literal["Available", "Deployed", "En Route", "Off Duty"]
MissionStatus = Literal["Pending", "In Progress", "Completed", "Aborted"]
RequestStatus = Literal["Pending Approval", "Approved", "Rejected", "Dispatched", "Delivered", "Fulfilled"]
StockStatus = Literal["Sufficient", "Low Stock", "Critical"]


# -------------------------------------------------------------
# Pagination envelope (opt-in on list endpoints via ?paginated=true)
# -------------------------------------------------------------
from typing import Generic, List, TypeVar  # noqa: E402

from pydantic import BaseModel  # noqa: E402

T = TypeVar("T")

DEFAULT_PAGE_LIMIT = 25
MAX_PAGE_LIMIT = 200


class Page(BaseModel, Generic[T]):
    """One server-side page: ``items`` is rows [offset, offset+limit) of the
    filtered, deterministically ordered result; ``total`` counts the whole
    filtered result. An offset beyond ``total`` yields an empty ``items``."""

    items: List[T]
    total: int
    limit: int
    offset: int
