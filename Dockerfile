# syntax=docker/dockerfile:1

# Build stage: install the locked runtime dependencies into /app/.venv.
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# Final stage: the venv, the app and the migrations; nothing else.
FROM python:3.14-slim-bookworm
LABEL org.opencontainers.image.source="https://github.com/hummerichsander/table-tennis" \
      org.opencontainers.image.title="ITP Open" \
      org.opencontainers.image.description="Community-run Elo ladder, match tracker and awards for table-tennis players at ITP Heidelberg"
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATABASE_URL=sqlite:////data/itp-open.db
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/entrypoint.sh \
    && mkdir /data \
    && chown 10001:10001 /data
USER 10001
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"]
ENTRYPOINT ["entrypoint.sh"]
