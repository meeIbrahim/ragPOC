# Analytics image (epic 3 #9). Build context: services/analytics.
# Runtime only: no dev, golden (rag-service) or parity (ranx, numba) groups. `analytics serve`
# never imports rag, so the image needs nothing outside this folder.

FROM python:3.13-slim

# uv, pinned to the version the lockfile was written with (same as rag-service).
COPY --from=ghcr.io/astral-sh/uv:0.10.9 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app
# hatchling builds the project, so the files named in pyproject.toml must be present.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-group golden --no-group parity

# /data holds the store (the analytics_db volume copies this ownership on first use).
RUN useradd --uid 10001 --create-home app && mkdir -p /data /eval && chown app /data
USER app
# compose mounts the repo's evals/ at /eval/evals; serve finds it by walking up from here.
WORKDIR /eval

# Last, so a new commit rebuilds only this layer (Decision 11; `make stack` passes GIT_SHA).
ARG GIT_SHA=unknown
ENV ANALYTICS_SHA=$GIT_SHA

CMD ["analytics", "serve", "--config", "/config/analytics.toml"]
