# Demo Agent Dockerfile
# Lightweight agent for real multi-agent (A2A) testing.

# Base pinned by digest for reproducible builds: `python:3.11-slim`
# (bookworm-based) resolved from Docker Hub on 2026-10-03.
FROM python:3.11-slim@sha256:bab1b7ef4b450c81002278d035eff85ebe394ae94df904f7a3ba14f7e16e487b

WORKDIR /app

# Install dependencies (curl is used by the healthcheck).
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# NOTE: the docker-compose build context is the repo root (.), so COPY sources
# must be paths relative to the repo root, not relative to this Dockerfile.
COPY agents_memory/testing/demo_agent/requirements.demo.txt .

RUN pip install --no-cache-dir -r requirements.demo.txt

# Copy agent code (main.py lands at /app/main.py for `uvicorn main:app`).
COPY agents_memory/testing/demo_agent/ .

# Log directory: the app logs to stderr, but keep a writable dir in case a
# file sink is enabled; it must belong to the runtime user below.
RUN mkdir -p /app/logs

# Run as a non-root user. Nothing in this image needs root: the app listens
# on 8000 (>1024), pip installs happen above as root into system site-packages
# (world-readable), and the app only reads the ro-mounted /app/config.
RUN useradd --create-home --uid 10001 app \
    && chown -R app:app /app
USER app

# Expose port
EXPOSE 8000

# Healthcheck (runs as the `app` user; curl needs no root).
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Start the agent
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
