from typing import Literal

# -------------------------------------------------------------
# Common Enums / Literal Types
# -------------------------------------------------------------
UserRole = Literal[
    "Disaster Management Officer",
    "Rescue Coordinator",
    "Resource Manager",
    "Government Administrator",
]

DisasterType = Literal[
    "Flood",
    "Landslide",
    "Flash Flood",
    "Forest Fire",
    "Severe Storm",
]

SeverityLevel = Literal["Critical", "High", "Medium", "Low"]
DisasterLevel = Literal["Level 1: District", "Level 2: State", "Level 3: Federal"]
IncidentStatus = Literal["Unverified", "Verified", "Responding", "Resolved", "Rejected"]
TeamStatus = Literal["Available", "Deployed", "En Route", "Off Duty"]
MissionStatus = Literal["Pending", "In Progress", "Completed", "Aborted"]
RequestStatus = Literal["Pending Approval", "Approved", "Rejected", "Dispatched", "Delivered", "Fulfilled"]
StockStatus = Literal["Sufficient", "Low Stock", "Critical"]
