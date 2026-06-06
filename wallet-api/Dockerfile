# --- Stage 1: Build dependencies ---
FROM python:3.13-slim AS builder

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    gcc \
    libc6-dev \
    && rm -rf /var/lib/apt/lists/*

# Install uv package manager
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# Create virtual environment and install dependencies directly from pyproject.toml
RUN uv venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY pyproject.toml .
RUN uv pip install --no-cache -r pyproject.toml


# --- Stage 2: Final runtime image ---
FROM python:3.13-slim

# Install system runtime dependencies (only libpq, no compilers)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy virtual environment from builder stage
COPY --from=builder /opt/venv /opt/venv

# Set environment paths and configuration
ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Create a secure non-root system user and group
RUN groupadd -g 10001 django && \
    useradd -u 10001 -g django -s /bin/bash -m django

# Copy application code and set ownership to django user
COPY --chown=django:django . .

# Switch to the secure non-root user
USER django

# Expose Gunicorn application port
EXPOSE 8000

# Start Gunicorn server
CMD ["gunicorn", "wallet_api_proj.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
