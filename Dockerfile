# Build stage: install the locked dependencies and the package into /app/.venv.
# The venv's scripts and python symlink hard-code /app/.venv and /usr/local/bin/python3.14:
# keep that path and the Python version identical in both stages.
FROM python:3.14-alpine AS build
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
# Compile .pyc now (site-packages is read-only at runtime); use the image's Python, never a downloaded one.
ENV UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE NOTICE ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# Runtime stage: the virtualenv plus git (wiki mirrors), no uv, no sources. Runs as uid 10001.
FROM python:3.14-alpine
RUN apk add --no-cache git \
 && adduser -D -u 10001 thalamus \
 && mkdir -p /data /config /run/secrets \
 && chown thalamus /data
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    THALAMUS_CONFIG=/config/thalamus.toml \
    THALAMUS_DATA_DIR=/data \
    PYTHONUNBUFFERED=1
USER thalamus
EXPOSE 8000
# The mounted config must set [server] host = "0.0.0.0"; the default 127.0.0.1 is unreachable from outside.
CMD ["thalamus", "serve"]
