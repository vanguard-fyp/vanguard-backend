# Vanguard Disaster Management System — Backend API

Enterprise-grade, high-performance RESTful API powering the **Vanguard Emergency & Disaster Management Command System**. Built with FastAPI, Pydantic V2, and Supabase.

---

## 🌟 Key Features

- **Modular Enterprise Architecture**: Organized into clean layers (`app/core`, `app/models`, `app/api/v1`, `app/services`).
- **Domain-Separated Pydantic Models**: Strict input validation and serialization contracts across all entities (`Incident`, `Mission`, `RescueTeam`, `ResourceItem`, `ResourceRequest`, `Announcement`, `User`).
- **High Concurrency & Non-Blocking I/O**: Multi-threaded execution for external Supabase database calls.
- **Thread-Safe In-Memory TTL Cache**: Sub-millisecond response times for heavy analytics and rolling metrics with instant write-invalidation.
- **Role-Based Authentication (RBAC)**: Secure JWT access tokens with multi-agency permission scopes (NADMA, SMART, BOMBA, APM, PDRM, ATM).
- **Interactive Documentation**: Auto-generated interactive API docs via Swagger UI and ReDoc.

---

## 🏗️ Architecture & Directory Structure

```
vanguard-backend/
├── app/
│   ├── main.py                         # Application factory, lifespan, CORS, middleware
│   │
│   ├── core/                           # Core utilities & singletons
│   │   ├── config.py                   # Pydantic BaseSettings (.env loader)
│   │   ├── database.py                 # Supabase client singleton & connection manager
│   │   ├── security.py                 # JWT token creation/decoding & auth dependencies
│   │   ├── cache.py                    # Thread-safe in-memory TTL caching decorator
│   │   └── logger.py                   # Structured JSON application logger
│   │
│   ├── models/                         # Domain Pydantic schemas (Validation & Response DTOs)
│   │   ├── common.py                   # Shared Enums/Literals (SeverityLevel, DisasterType, etc.)
│   │   ├── auth.py                     # LoginRequest, TokenResponse
│   │   ├── incident.py                 # IncidentBase/Create/Update/Response, MapPOI schemas
│   │   ├── mission.py                  # RescueTeam & Mission schemas
│   │   ├── resource.py                 # ResourceItem & ResourceRequest schemas
│   │   ├── announcement.py             # Public broadcast alert schemas
│   │   ├── analytics.py                # KPI sparklines, heatmaps, distribution schemas
│   │   ├── user.py                     # User management schemas
│   │   └── __init__.py                 # Unified model re-exports
│   │
│   ├── api/                            # API Layer
│   │   ├── router.py                   # API router aggregation
│   │   └── v1/                         # Versioned route endpoints
│   │       ├── auth.py                 # /api/v1/auth
│   │       ├── incidents.py            # /api/v1/incidents
│   │       ├── missions.py             # /api/v1/missions
│   │       ├── resources.py            # /api/v1/resources
│   │       ├── announcements.py        # /api/v1/announcements
│   │       ├── analytics.py            # /api/v1/analytics
│   │       └── users.py                # /api/v1/users
│   │
│   └── services/                       # Business logic & Supabase database layer
│       ├── base.py                     # DB connection assertion
│       ├── incident_service.py
│       ├── mission_service.py
│       ├── resource_service.py
│       ├── announcement_service.py
│       ├── analytics_service.py
│       ├── user_service.py
│       └── auth_service.py
│
├── main.py                             # Root entrypoint
├── pyproject.toml                      # Project metadata & dependencies
└── .env.development                    # Local development configuration
```

---

## 🚀 Quick Start

### 1. Prerequisites
- Python 3.11+
- [uv](https://docs.astral.sh/uv/) (recommended) or standard Python `venv`

### 2. Environment Setup
Create a `.env.development` or `.env` file in the root directory:

```ini
PROJECT_NAME="Vanguard Disaster Management API"
ENV="development"
PORT=8000
HOST="0.0.0.0"
LOG_LEVEL="INFO"

# JWT Security
SECRET_KEY="vanguard-eoc-super-secret-key-change-in-production-2026"
ACCESS_TOKEN_EXPIRE_MINUTES=1440

# CORS Allowed Origins
CORS_ORIGINS="http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"

# Supabase Credentials
SUPABASE_URL="https://your-project.supabase.co"
SUPABASE_KEY="your-anon-or-service-role-key"
SUPABASE_SERVICE_ROLE_KEY="your-service-role-key"
```

### 3. Installation & Run

Using `uv`:
```bash
# Install dependencies
uv sync

# Run development server
uv run python main.py
```

Or using standard `venv`:
```bash
# Create and activate virtual environment
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On Linux/macOS:
source .venv/bin/activate

# Install dependencies
pip install -e .

# Start development server with reload
python main.py
```

The server will start at `http://localhost:8000`.

---

## 📖 API Documentation

Once the server is running, navigate to:
- **Swagger UI Interactive Explorer**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc Technical Specification**: [http://localhost:8000/redoc](http://localhost:8000/redoc)
- **Service Healthcheck**: [http://localhost:8000/health](http://localhost:8000/health)

---

## 📡 Core API Endpoints

| Category | Method | Endpoint | Description |
|---|---|---|---|
| **Auth** | `POST` | `/api/v1/auth/login` | Authenticate officer with email |
| | `POST` | `/api/v1/auth/demo-token` | Generate demo JWT for simulation role |
| | `GET` | `/api/v1/auth/me` | Retrieve current authenticated user profile |
| **Incidents** | `GET` | `/api/v1/incidents` | List disaster incidents with filters |
| | `POST` | `/api/v1/incidents` | Create new disaster incident report |
| | `GET` | `/api/v1/incidents/{id}` | Get incident details & timeline |
| | `PATCH` | `/api/v1/incidents/{id}` | Update incident details/severity/status |
| | `GET` | `/api/v1/incidents/pois` | List GIS Points of Interest (Shelters, Hospitals) |
| **Operations**| `GET` | `/api/v1/missions` | List tactical disaster rescue missions |
| | `POST` | `/api/v1/missions` | Dispatch rescue mission |
| | `GET` | `/api/v1/missions/teams`| List SAR & emergency relief squads |
| **Resources** | `GET` | `/api/v1/resources/inventory` | List warehouse stock levels |
| | `GET` | `/api/v1/resources/requests` | List emergency aid requisitions |
| | `POST`| `/api/v1/resources/requests/{id}/approve` | Approve aid requisition |
| **Alerts** | `GET` | `/api/v1/announcements`| List public safety alerts |
| | `POST`| `/api/v1/announcements`| Broadcast emergency public advisory |
| **Analytics** | `GET` | `/api/v1/analytics/kpi-trends` | Real-time rolling KPI metrics |
| | `GET` | `/api/v1/analytics/activity-feed` | Chronological EOC activity feed |
| | `GET` | `/api/v1/analytics/network-graph` | Command network topology graph |
| | `GET` | `/api/v1/analytics/state-heatmap` | State disaster distribution heatmap |
