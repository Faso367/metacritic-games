FROM ghcr.io/astral-sh/uv:latest AS uv

FROM python:3.12-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY backend/pyproject.toml backend/uv.lock ./
COPY backend/src ./src
RUN uv sync --frozen --extra speech --no-dev

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
