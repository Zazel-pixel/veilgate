# syntax=docker/dockerfile:1
FROM python:3.13-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE NOTICE ./
RUN uv sync --frozen --no-install-project --no-group dev
COPY veilgate ./veilgate
RUN uv sync --frozen --no-group dev

FROM python:3.13-slim
RUN useradd --system --uid 10001 --no-create-home veilgate
WORKDIR /app
COPY --from=build --chown=root:root /app /app
ENV PATH="/app/.venv/bin:$PATH" \
    VEILGATE_HOST=0.0.0.0 \
    VEILGATE_PORT=8787 \
    VEILGATE_DEMO=0 \
    VEILGATE_SESSIONS=0 \
    PYTHONUNBUFFERED=1
USER veilgate
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=3s --start-period=30s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/healthz')"
CMD ["veilgate"]
