# syntax=docker/dockerfile:1
# Use official Python runtime as a parent image
FROM python:3.10-slim

# Set environment variables to prevent Python from writing pyc files
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Install system dependencies (required for some audio libs)
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y \
    build-essential \
    libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .

# 1. Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

# 2. Use uv to install (it's way faster)
# Note: --system installs into the container's global python, which is fine for Docker
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --system -r requirements.txt

# Copy server code
COPY server.py .

# Expose port
EXPOSE 9000

# Command to run the application
CMD ["python", "server.py"]
