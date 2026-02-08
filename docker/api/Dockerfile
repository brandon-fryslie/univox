# Use a lightweight Python image
FROM python:3.11-slim

# Set working directory
WORKDIR /app

# ✅ INSTALL MAINTENANCE TOOLS
# curl: for testing API endpoints
# vim: for editing files inside container
# net-tools: gives you 'netstat' to check ports
# iputils-ping: allows 'ping' to check connectivity
RUN apt-get update && apt-get install -y \
    curl \
    vim \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Set uv to install packages system-wide
ENV UV_SYSTEM_PYTHON=1

# Copy dependency files from docker/api directory
COPY docker/api/pyproject.toml docker/api/uv.lock* ./

# Install dependencies using uv
RUN uv sync --frozen --no-dev || uv pip install --system --no-cache -r pyproject.toml

# Copy source code
COPY src/ /app/src/

# Expose port
EXPOSE 8000

# Default command
CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]