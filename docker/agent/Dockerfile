FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
# - build-essential: Required for compiling Python packages
# - portaudio19-dev: Required for sounddevice (audio I/O)
# - python3-dev: Python development headers
# - libsndfile1: Required for audio file processing
# - ffmpeg: Required for audio format conversion (optional, for openwakeword)
RUN apt-get update && apt-get install -y \
    build-essential \
    portaudio19-dev \
    python3-dev \
    libsndfile1 \
    ffmpeg \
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

CMD ["python3", "src/agent/main.py"]