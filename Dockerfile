# Bharat Rail 3D backend — DEMO runtime (FastAPI + SQLite simulator)
# Build: docker build -t bharat-rail-backend .
FROM python:3.12-slim

WORKDIR /app/backend

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ENVIRONMENT=production

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY backend/scripts ./scripts

RUN useradd -m -u 1000 appuser && mkdir -p /app/backend/data && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# python:3.12-slim has no curl — healthcheck via stdlib urllib. /health returns
# 503 when simulator ticks go stale, so a stalled telemetry loop is restarted.
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4)" || exit 1

# Single worker is required: the telemetry hub/simulator is in-process.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
