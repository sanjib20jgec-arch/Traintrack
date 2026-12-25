# Bharat Rail 3D - Multi-stage Docker Production Build

# ===== Build Stage =====
FROM python:3.12-slim AS builder

# Set working directory
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY backend/requirements*.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ===== Application Stage =====
FROM python:3.12-slim

WORKDIR /app

# Install runtime dependencies (lighter than builder)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN useradd -m -u 1000 appuser
USER appuser

# Copy application code from builder
COPY --from=builder /app /app

# Copy migration files
COPY backend/migrations /app/backend/migrations

# Copy production configuration
COPY backend/app/production.py /app/backend/app/production.py

# Expose application port
EXPOSE 8000

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ENVIRONMENT=production

# Health check
HEALTHCHECK CMD curl -f http://localhost:8000/api/v1/health || exit 1

# Start gunicorn
CMD ["gunicorn", "app.main:app", "--config", "gunicorn.conf.py"]