# syntax=docker/dockerfile:1.7
# Vanguard backend (FastAPI). Build:  docker build -t vanguard-backend .
# Env vars are injected at run time (compose env_file); no .env file is baked in.

FROM python:3.14-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first so code edits do not reinstall them.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY main.py ./
COPY app ./app
COPY agent ./agent

FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/app/.venv/bin:$PATH \
    TZ=Asia/Kuala_Lumpur \
    ENV=production
# python:slim already ships /usr/share/zoneinfo, so TZ works without apt.
RUN useradd --system --uid 10001 --home-dir /app app
WORKDIR /app
COPY --from=build /app /app
# Climatology/terrain JSON caches live here (mounted as a volume in prod).
RUN mkdir -p /app/.cache && chown app:app /app/.cache
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)" || exit 1
# One worker only: the prediction / MET schedulers run inside the process.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
