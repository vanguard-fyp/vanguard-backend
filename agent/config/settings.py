import os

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


class AgentSettings(BaseSettings):
    """
    Configuration for the Vanguard Agent AI system.

    Single source of truth for Gemini model names, LLM resilience policy, and
    prediction parameters. Model names must never be hard-coded elsewhere
    (Req 16.2, 16.4).
    """

    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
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
    FALLBACK_LLM_MODEL: str = Field(default="nvidia/nemotron-3-super-120b-a12b:free,google/gemma-4-31b-it:free,google/gemma-4-26b-a4b-it:free,dots-studio/dots-3-note-preview:free,thinkingmachines/inkling:free")
    # Groq (OpenAI-compatible, free tier without a card; limits are per model).
    # Comma-separated model ids, tried in order. Fast, so tried before OpenRouter.
    GROQ_API_KEY: str = Field(default="")
    GROQ_BASE_URL: str = Field(default="https://api.groq.com/openai/v1")
    GROQ_MODEL: str = Field(default="openai/gpt-oss-120b,qwen/qwen3.8-27b,openai/gpt-oss-20b")
    # Groq currently lists no image-capable chat model; leave empty unless one appears.
    GROQ_VISION_MODEL: str = Field(default="")
    # Order of the OpenAI-compatible providers after Gemini: groq, openrouter
    # (openrouter = the FALLBACK_LLM_* settings). Providers without a key are skipped.
    LLM_FALLBACK_ORDER: str = Field(default="groq,openrouter")

    # Real-world places for evacuation planning / shelter evidence, tried in
    # order (agent/tools/gis/places.py). Providers without a key are skipped.
    PLACES_PROVIDER_ORDER: str = Field(default="google,geoapify,overpass")
    GOOGLE_PLACES_API_KEY: str = Field(default="")
    GEOAPIFY_API_KEY: str = Field(default="")
    # NASA FIRMS active-fire detections (free MAP_KEY from firms.modaps.eosdis.nasa.gov).
    # Without it, fire incidents report satellite detections as unavailable.
    FIRMS_MAP_KEY: str = Field(default="")

    # Image-capable models on the same provider, used for photo checks when Gemini
    # is unavailable (comma-separated, tried in order).
    FALLBACK_VISION_MODEL: str = Field(default="google/gemma-4-31b-it:free,google/gemma-4-26b-a4b-it:free,dots-studio/dots-3-note-preview:free,thinkingmachines/inkling:free")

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
