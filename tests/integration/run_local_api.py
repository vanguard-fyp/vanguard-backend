"""Run the real API against the disposable Supabase instance, never development data."""

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT.parent / "doc/implementation-2026-10-27"
status = json.loads((ARTIFACTS / "local-status.private.json").read_text(encoding="utf-8-sig"))
assert urlparse(status["API_URL"]).hostname in {"127.0.0.1", "localhost"}
assert urlparse(status["DB_URL"]).port == 54322
os.environ.update({
    "ENV": "test", "SUPABASE_URL": status["API_URL"],
    "SUPABASE_KEY": status["ANON_KEY"], "SUPABASE_SERVICE_ROLE_KEY": status["SERVICE_ROLE_KEY"],
    "SECRET_KEY": status["JWT_SECRET"], "AGENT_CHECKPOINT_DSN": "", "DATABASE_URL": "",
    "PUSH_DISPATCH_MODE": "off", "CORS_ORIGINS": "http://127.0.0.1:5175,http://localhost:5175",
    "GEMINI_API_KEY": "", "GROQ_API_KEY": "", "FALLBACK_LLM_API_KEY": "",
    "GOOGLE_PLACES_API_KEY": "", "GEOAPIFY_API_KEY": "",
})
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8010, lifespan="off")
