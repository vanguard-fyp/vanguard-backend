import os

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Explicitly load .env.development or .env using python-dotenv,
# mirroring the existing app/core/config.py pattern.
if os.path.exists(".env.development"):
    load_dotenv(".env.development")
load_dotenv(".env")


class AgentSettings(BaseSettings):
    """
    Configuration for the Vanguard Agent AI system.

    Single source of truth for Gemini model names, LLM resilience policy, and
    prediction parameters. Model names must never be hard-coded elsewhere
    (Req 16.2, 16.4).
    """

    model_config = SettingsConfigDict(
        env_file=(".env.development", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM credentials and model selection
    GEMINI_API_KEY: str = Field(default="")
    GEMINI_MODEL_DEFAULT: str = "gemini-3.5-flash-lite"
    GEMINI_MODEL_LITE: str = "gemini-3.5-flash-lite"
    GEMINI_MODEL_FALLBACK: str = "gemini-3.6-flash"

    # OpenAI-compatible fallback provider (OpenRouter, xAI Grok, Groq, DeepSeek)
    FALLBACK_LLM_API_KEY: str = Field(default="")
    FALLBACK_LLM_BASE_URL: str = Field(default="https://openrouter.ai/api/v1")
    # Comma-separated; tried in order. Free models are retired often, so list several.
    FALLBACK_LLM_MODEL: str = Field(default="nvidia/nemotron-3-super-120b-a12b:free,google/gemma-4-31b-it:free")

    # Optional/future-use: default embedding model for agent/models/embeddings.py.
    # Config-overridable (set GEMINI_EMBEDDING_MODEL in the environment to change).
    # No current requirement needs vector search; this exists only so the model
    # name is never hard-coded if semantic retrieval is added later (Req 17.3).
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"

    # LLM resilience policy
    LLM_TIMEOUT_SECONDS: int = 30
    LLM_MAX_RETRIES: int = 2

    # Prediction parameters
    PREDICTION_RADIUS_KM: float = 50.0
    PREDICTION_WINDOW_HOURS: int = 72
    CRITICAL_SEVERITY_THRESHOLD: str = "Critical"

    # Two-stage emerging-hazard detector (Stage A: deterministic score 0-100).
    # A predicted incident is flagged when the computed hazard score meets this
    # threshold. Tune per deployment; LLM is used only for the advisory text.
    PREDICTION_SCORE_THRESHOLD: int = 55
    # Open-Meteo rainfall-accumulation thresholds (mm) used by the weather
    # signal. MET Malaysia: ~60mm/24h heavy, ~240mm/24h extreme.
    RAINFALL_HEAVY_MM_24H: float = 60.0
    RAINFALL_EXTREME_MM_24H: float = 240.0
    # Sustained wind threshold (km/h) that counts as a severe-storm signal.
    WIND_SEVERE_KMH: float = 60.0



# Module-level singleton — import this everywhere instead of constructing anew.
agent_settings = AgentSettings()
