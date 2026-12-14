# syntax=docker/dockerfile:1.7
# Build context: repository root (needs packages/analyzer-configs and the uv workspace).
#   docker build -f apps/api/Dockerfile -t codeguardian-api .

# --- ESLint + plugins, vendored from our pinned lockfile (never from submitted code) ----
FROM node:22-slim AS eslint
RUN corepack enable
WORKDIR /src
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY apps/web/package.json apps/web/
COPY packages/analyzer-configs/eslint/package.json packages/analyzer-configs/eslint/
RUN pnpm install --frozen-lockfile --filter @codeguardian/eslint-config --prod \
 && pnpm --filter @codeguardian/eslint-config deploy --legacy --prod /out

# --- Python app --------------------------------------------------------------------------
FROM python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv \
    ANALYZER_CONFIGS_DIR=/app/packages/analyzer-configs \
    SEMGREP_SEND_METRICS=off SEMGREP_ENABLE_VERSION_CHECK=0
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
# Node runtime for ESLint only (no npm, no corepack in the final image).
COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node
WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY apps/api/pyproject.toml apps/api/
COPY eval/pyproject.toml eval/
RUN uv sync --frozen --no-dev --package codeguardian --extra semgrep --no-install-workspace

COPY packages/analyzer-configs packages/analyzer-configs
COPY --from=eslint /out/node_modules packages/analyzer-configs/eslint/node_modules
COPY apps/api apps/api
RUN uv sync --frozen --no-dev --package codeguardian --extra semgrep

RUN useradd --create-home --uid 10001 app && mkdir -p /tmp/cg && chown -R app /tmp/cg
USER app
ENV WORKSPACE_ROOT=/tmp/cg PATH=/app/.venv/bin:$PATH
EXPOSE 8000
WORKDIR /app/apps/api
# Migrate, then serve. Render sets $PORT.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn codeguardian.main:app_factory --factory --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
