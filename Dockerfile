# Lastgoals24 - production image
#   docker build -t lastgoals24 .
#   docker run --rm -p 8000:8000 lastgoals24                          # mock mode
#   docker run --rm -p 8000:8000 -e API_FOOTBALL_KEY=... lastgoals24  # real data
#
# The state lives in memory: run exactly one process (no --workers > 1).

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Dependencies first, so code changes do not reinstall them.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend ./backend
COPY frontend ./frontend

# /app/data holds the match pages, the visitor statistics and, with ENABLE_ACCOUNTS, the
# account database; mount a volume there to keep them.
RUN useradd --system --no-create-home lastgoals \
    && install -d -o lastgoals -m 700 /app/data
USER lastgoals

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"

# Open SSE streams never close by themselves: do not wait for them on shutdown.
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--timeout-graceful-shutdown", "2"]
