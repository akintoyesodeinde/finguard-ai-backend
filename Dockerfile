# syntax=docker/dockerfile:1.10
# Multi-stage production-oriented FinGuard AI Backend Dockerfile (Python 3.13 + uv)

FROM ghcr.io/astral-sh/uv:0.13.6 AS uv_bin

FROM python:3.13.18-slim-bookworm AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_HTTP_TIMEOUT=300 \
    UV_CONCURRENT_DOWNLOADS=4 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY --from=uv_bin /uv /uvx /usr/local/bin/

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock .python-version README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY ml ./ml
COPY migrations ./migrations
COPY scripts ./scripts
COPY alembic.ini ./

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

FROM python:3.13.18-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app"

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    curl \
    ca-certificates \
    default-mysql-client \
    && curl -fsSL https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -o /etc/ssl/certs/rds-global-bundle.pem \
    && chmod 644 /etc/ssl/certs/rds-global-bundle.pem \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 finguard \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin finguard

WORKDIR /app

COPY --from=builder --chown=finguard:finguard /app/.venv /app/.venv
COPY --from=builder --chown=finguard:finguard /app/app /app/app
COPY --from=builder --chown=finguard:finguard /app/ml /app/ml
COPY --from=builder --chown=finguard:finguard /app/migrations /app/migrations
COPY --from=builder --chown=finguard:finguard /app/scripts /app/scripts
COPY --from=builder --chown=finguard:finguard /app/alembic.ini /app/alembic.ini

RUN mkdir -p /app/local_storage /app/ml/artifacts /app/mlruns /app/backups \
    && chown -R finguard:finguard /app/local_storage /app/ml/artifacts /app/mlruns /app/backups

USER finguard

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/health/live || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
