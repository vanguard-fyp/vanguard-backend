# Vanguard Backend

API and AI layer for **Vanguard**, an AI-assisted disaster management system for Malaysia. It serves the officer web console, the citizen app and the flood sensors, runs the early-warning scan, and hosts the LangGraph agents.

![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?logo=langchain&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-3FCF8E?logo=supabase&logoColor=white)
![AWS](https://img.shields.io/badge/AWS-232F3E?logo=amazonwebservices&logoColor=white)
![Terraform](https://img.shields.io/badge/Terraform-844FBA?logo=terraform&logoColor=white)

**Links:** [Organisation](https://github.com/vanguard-fyp) · [Web console](https://github.com/vanguard-fyp/vanguard-frontend) · [Mobile app](https://github.com/vanguard-fyp/vanguard-mobile) · [Flood sensor](https://github.com/vanguard-fyp/vanguard-iot) · [Infrastructure](infra/README.md) · [Push worker](cloud/push_worker/README.md)

## Features

| Area | What it covers |
|---|---|
| Incidents | Reports, verification, duplicate checks, AI assessment (exposure, priority, rescue team ranking), SITREP PDF |
| Early warnings | Timed scan of every district: flood, flash flood, landslide, storm, forest fire, drought and haze from forecasts, plus GDACS alerts and JPS gauges. Stored apart from incidents until an officer promotes one |
| Rescue | Teams, missions, citizen SOS (acknowledge, dispatch, link or close with a reason) |
| Resources | Warehouses, stock, requests through approval, dispatch and delivery |
| Communication | Broadcasts to citizens, with push delivery counts |
| Analytics | Trends by year or monsoon season, executive PDF and Excel, national SITREP |
| Copilot | Officer questions, daily tasks and drafts, each action approved by a person |
| IoT | Signed sensor uploads and SOS relayed by a sensor |

**How AI is used:** scores and figures come from code and data; the LLM only writes explanations and drafts, which are checked against the evidence. Flood warnings use each district's own rainfall history (ERA5, 1995–2024) and are back-tested against NADMA flood records. The LLM chain is Gemini, then Groq or OpenRouter; if all fail, rule-based text is used and labelled.

## Getting started

### Prerequisites

- Python 3.14 and [uv](https://docs.astral.sh/uv/)
- A [Supabase](https://supabase.com/) project
- Optional: a [Gemini API key](https://aistudio.google.com/apikey) for AI text

### 1. Configure

```bash
cp .env.example.development .env.development
```

| Variable | For | Required |
|---|---|---|
| `SECRET_KEY` | Signing tokens | Yes |
| `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_SERVICE_ROLE_KEY` | Database | Yes |
| `CORS_ORIGINS` | Web console origin, e.g. `http://localhost:5173` | Yes |
| `GEMINI_API_KEY` | AI text | Recommended |
| `FALLBACK_LLM_API_KEY`, `GROQ_API_KEY` | AI fallback | Optional |
| `GOOGLE_PLACES_API_KEY`, `GEOAPIFY_API_KEY` | Nearby places (Overpass is the free fallback) | Optional |
| `FIRMS_MAP_KEY` | Satellite fire detections | Optional |
| `IOT_UPLOAD_KEY` | Sensor uploads; must match the firmware | IoT only |
| `PUSH_DISPATCH_MODE` and related | Phone notifications | Optional |

Without an LLM key everything still runs: AI text falls back to rules or reports that it's unavailable.

### 2. Set up the database

In the Supabase SQL editor, for a new project:

1. Run `supabase/refine-schema.sql`.
2. Load the districts: `uv run python supabase/sync_administrative_areas.py`
3. Run `supabase/refine-seed.sql` for sample data.
4. Create officer accounts: edit the list in `supabase/create-admin.py`, then `uv run python supabase/create-admin.py`
5. For voice calls, deploy the Edge Functions in `supabase/functions/`.

For an existing database, run only the new files in `supabase/migrations/`, oldest first.

### 3. Run

```bash
uv sync
uv run python main.py
```

| URL | What |
|---|---|
| http://localhost:8000/docs | Interactive API docs (Swagger) |
| http://localhost:8000/redoc | API reference (ReDoc) |
| http://localhost:8000/health | Health check |

All routes are under `/api/v1`.

## Testing

```bash
uv run pytest -q --deselect tests/intelligence/test_prediction_scan.py
```

`test_prediction_scan.py` calls live weather services, so it's left out of routine runs. Set `RUN_LOCAL_INTEGRATION=1` (local stack) or `PG_TEST_ADMIN_DSN` (dispatch SQL tests) to run those groups.

## Project structure

```
app/
  api/v1/        routes, one folder per area
  services/      business logic (intelligence/ = early-warning scan, climatology, assessment)
  models/        Pydantic schemas
  core/          settings, security, database client, cache, logging
agent/           LangGraph agents, nodes, tools, prompts, guardrails, LLM factory
supabase/        schema, seed, migrations, Edge Functions
cloud/           push notification worker (AWS Lambda)
infra/           Terraform for AWS
deploy/          production Docker Compose and Caddy
evaluation/      flood back-test against NADMA records
tests/
```

## Deployment

| Part | How |
|---|---|
| API | Docker behind Caddy (TLS) on AWS Lightsail. A push to `main` runs [deploy.yml](.github/workflows/deploy.yml): build, ship, smoke-test `/health` |
| Infrastructure | Terraform: Lightsail, SQS, Lambda, EventBridge, SSM, budget alert. See [infra/README.md](infra/README.md) |
| Push notifications | SQS → Lambda worker → Firebase. See [cloud/push_worker/README.md](cloud/push_worker/README.md) |
| Database | Supabase (Postgres, Auth, Storage, Edge Functions) |
