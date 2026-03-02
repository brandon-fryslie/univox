FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
# - build-essential: Required for compiling Python packages
# - portaudio19-dev: Required for sounddevice (audio I/O)
# - python3-dev: Python development headers
# - libsndfile1: Required for audio file processing
# - ffmpeg: Required for audio format conversion
RUN apt-get update && apt-get install -y \
    build-essential \
    portaudio19-dev \
    python3-dev \
    libsndfile1 \
    ffmpeg \
    curl \
    vim \
    ngrep \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# 🟢 OPTIMIZATION: Setup Virtual Environment
# Setting PATH ensures all subsequent commands use the venv automatically
ENV VIRTUAL_ENV=/app/.venv
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

# Create the virtual environment
RUN uv venv

# Copy dependency files
COPY docker/agent/pyproject.toml ./

# 🟢 SURGICAL FIX: Install dependencies and PyTorch correctly
# 1. Installs project deps from toml
# 2. Installs torch CPU version (Optimized for size/compatibility)
# 3. Installs openwakeword/onnx
# Note: We removed --system because we are using the venv
RUN uv pip install --no-cache -r pyproject.toml && \
    uv pip install --no-cache openwakeword>=0.6.0 onnxruntime>=1.16.0 && \
    uv pip install --no-cache torch --index-url https://download.pytorch.org/whl/cpu

# Pre-download OpenWakeWord built-in models during build
# This avoids delays on first run and ensures models are available
RUN python3 -c "from openwakeword import Model; Model(wakeword_models=['hey_jarvis', 'hey_mycroft'], inference_framework='onnx')" || echo "Model download completed with warnings"

# Create directories for wake word models
RUN mkdir -p /app/wakeword_models/built-in /app/wakeword_models/custom

# Copy source code
COPY src/ /app/src/

# Run from docker-compose
#CMD ["python3", "src/agent/main.py"]