# ==========================================
# Stage 1: Builder
# ==========================================
FROM python:3.11-slim AS builder

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends curl build-essential

# Install uv (The ultra-fast rust-based package manager)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# Create the virtual environment
RUN uv venv /opt/venv
ENV VIRTUAL_ENV=/opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install core router dependencies (FastAPI, Redis, LlamaIndex)
RUN uv pip install \
    fastapi \
    uvicorn \
    redis \
    llama-index-core \
    llama-index-llms-openai \
    pydantic \
    python-dotenv

# ==========================================
# Stage 2: Runner
# ==========================================
FROM python:3.11-slim

WORKDIR /app

# Copy the pre-built virtual environment from builder
COPY --from=builder /opt/venv /opt/venv

# Ensure Python uses the virtual environment
ENV VIRTUAL_ENV=/opt/venv
ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONPATH=/app

# Create necessary directories
RUN mkdir -p /app/src/router

# Copy the router code (mounted via docker-compose during dev, but good practice to COPY)
COPY src/router /app/src/router

# Run the FastAPI Router
CMD ["uvicorn", "src.router.main:app", "--host", "0.0.0.0", "--port", "8001"]
