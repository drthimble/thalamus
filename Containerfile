# Build stage: install the locked dependencies and the package into /app/.venv.
FROM python:3.13-alpine AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.23 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# Runtime stage: only the virtualenv, no uv, no sources. Runs as uid 10001.
FROM python:3.13-alpine
RUN adduser -D -u 10001 kp \
 && mkdir -p /data /config /run/secrets \
 && chown kp /data
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    KP_CONFIG=/config/knowledge-proxy.toml \
    KP_DATA_DIR=/data \
    PYTHONUNBUFFERED=1
USER kp
EXPOSE 8000
# The mounted config must set [server] host = "0.0.0.0"; the default 127.0.0.1 is unreachable from outside.
CMD ["kp", "serve"]
