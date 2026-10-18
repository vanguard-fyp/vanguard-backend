"""Optional semantic-embedding helper for the agent layer.

OPTIONAL AND CURRENTLY UNUSED. No current requirement needs vector search, so
nothing in the agent system imports or calls this module yet. It exists as a
thin, documented seam for *future* semantic retrieval — e.g. incident similarity
search or retrieval-augmented generation (RAG) — and is gated behind explicit
use: importing it performs no network or credential access, and no embedding
call happens until :func:`embed_text` / :func:`embed_texts` is invoked.

Thin wrapper over the ``google-genai`` embeddings API (verified against the
installed SDK, v2.28.0):

    client.models.embed_content(model=<str>, contents=<str | list[str]>)
        -> EmbedContentResponse
    response.embeddings            # list[ContentEmbedding]
    response.embeddings[i].values  # list[float]

The embedding model name is always resolved from
:data:`agent_settings.GEMINI_EMBEDDING_MODEL` (config-overridable) and never
hard-coded here, mirroring the model-selection policy in ``agent/models/llm.py``.

Failure behaviour: on an API error the error is logged and re-raised (callers
decide how to degrade). This matches the resilience style of ``llm.py``, which
also re-raises after logging rather than silently returning an empty result.
"""

from __future__ import annotations

from typing import Any

from google.genai.errors import APIError

from app.core.logger import logger
from agent.config.settings import agent_settings
from agent.models.llm import get_client


def _resolve_model(model: str | None) -> str:
    """Resolve the embedding model name, defaulting to the configured default."""
    return model if model else agent_settings.GEMINI_EMBEDDING_MODEL


def embed_texts(texts: list[str], *, model: str | None = None) -> list[list[float]]:
    """Embed a batch of texts, returning one float vector per input text.

    The ``google-genai`` ``embed_content`` call accepts a list of strings and
    returns an ``EmbedContentResponse`` whose ``.embeddings`` is a list of
    ``ContentEmbedding`` (one per input), each exposing ``.values``.

    Lazy client construction (via :func:`agent.models.llm.get_client`) means
    importing this module touches neither the network nor credentials; the
    client is built only when this function runs.

    The model name defaults to ``GEMINI_EMBEDDING_MODEL`` (never hard-coded). On
    API failure the error is logged and re-raised.
    """
    if not texts:
        return []

    resolved_model = _resolve_model(model)
    client = get_client()

    try:
        # The SDK's list types are invariant; a plain list of strings is valid input.
        contents: list[Any] = list(texts)
        response = client.models.embed_content(model=resolved_model, contents=contents)
    except APIError as exc:
        logger.error(
            "embed_texts failed for model %s (%d texts): %s",
            resolved_model,
            len(texts),
            exc,
        )
        raise

    embeddings = response.embeddings or []
    return [list(embedding.values or []) for embedding in embeddings]


def embed_text(text: str, *, model: str | None = None) -> list[float]:
    """Embed a single text and return its float vector.

    Thin convenience wrapper over :func:`embed_texts`. Returns an empty list if
    the SDK yields no embedding for the input. The model name defaults to
    ``GEMINI_EMBEDDING_MODEL`` (never hard-coded). On API failure the error is
    logged and re-raised.
    """
    vectors = embed_texts([text], model=model)
    return vectors[0] if vectors else []
