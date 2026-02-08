FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    portaudio19-dev \
    python3-dev \
    curl \
    vim \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

ENV UV_SYSTEM_PYTHON=1

# Copy lock files
COPY docker/agent/pyproject.toml docker/agent/uv.lock* ./

# Install exact versions from lock file
RUN uv sync --frozen --no-dev || uv pip install --system --no-cache -r pyproject.toml

# Copy source code
COPY src/ /app/src/

EXPOSE 8000

CMD ["python3", "src/agent/main.py"]