import os
from typing import List
from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Load .env.<ENV> (e.g. .env.development locally), then .env. ENV comes from the
# real environment and defaults to development, so production never reads the
# local development file. In containers the variables are injected directly and
# neither file exists.
_ENV_NAME = os.getenv("ENV", "development").strip().lower()
ENV_FILES = tuple(f for f in (f".env.{_ENV_NAME}", ".env") if os.path.exists(f))
for _env_file in ENV_FILES:
    load_dotenv(_env_file)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    PROJECT_NAME: str = "Vanguard Disaster Management API"
    VERSION: str = "0.1.0"
    ENV: str = "development"
    PORT: int = 8000
    HOST: str = "0.0.0.0"
    LOG_LEVEL: str = "INFO"

    # Security & JWT Token Config
    SECRET_KEY: str = Field(default="vanguard-eoc-super-secret-key-change-in-production-2026")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours

    # CORS origins as comma-separated or list
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"

    # Where the web dashboard runs. Invite emails send new officers to
    # {FRONTEND_URL}/set-password; add that URL to Supabase Auth → URL
    # Configuration → Redirect URLs or Supabase falls back to the Site URL.
    FRONTEND_URL: str = "http://localhost:5173"

    # Supabase credentials
    SUPABASE_URL: str = Field(default="")
    SUPABASE_KEY: str = Field(default="")
    SUPABASE_SERVICE_ROLE_KEY: str = Field(default="")

    # Emerging-hazard prediction scan (writes hazard_predictions, never incidents).
    # Default for the admin setting of the same name (System Administration);
    # 0 = off. The scheduler re-reads the setting every cycle.
    PREDICTION_SCAN_INTERVAL_MINUTES: int = 60
    # Show the "run prediction scan now" test control in non-production builds.
    ALLOW_MANUAL_PREDICTION_SCAN: bool = True

    # Citizen push notifications. The API only queues jobs in push_jobs; the
    # worker in cloud/push_worker (AWS Lambda fed by SQS) sends them.
    #   off    — queue only (jobs wait as "queued" until a worker sweeps them)
    #   http   — POST {"job_id"} to PUSH_DISPATCH_URL (worker's HTTP trigger)
    #   sqs    — send {"job_id"} to PUSH_SQS_QUEUE_URL (the worker Lambda's queue)
    PUSH_DISPATCH_MODE: str = "off"
    PUSH_DISPATCH_URL: str = ""
    # Shared secret sent as X-Push-Secret (http mode); the worker checks it.
    PUSH_DISPATCH_SECRET: str = ""
    # https://sqs.<region>.amazonaws.com/<account-id>/vanguard-prod-push. boto3 reads
    # AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY (a send-only IAM user) itself.
    PUSH_SQS_QUEUE_URL: str = ""
    PUSH_DISPATCH_TIMEOUT_SECONDS: int = 30

    # Flood sensor nodes sign their uploads with this; must match secrets.h in
    # the firmware. Uploads are refused while it is empty.
    IOT_UPLOAD_KEY: str = ""

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def is_supabase_configured(self) -> bool:
        has_key = bool(self.SUPABASE_SERVICE_ROLE_KEY or self.SUPABASE_KEY)
        return bool(self.SUPABASE_URL and has_key and "your-project" not in self.SUPABASE_URL)


settings = Settings()
