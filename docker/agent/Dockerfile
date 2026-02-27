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

ENV UV_SYSTEM_PYTHON=1

# Copy dependency files
COPY docker/agent/pyproject.toml ./

# Install dependencies
# Note: We don't use --frozen because uv.lock is generated at build time
RUN uv pip install --system --no-cache -r pyproject.toml

# Install openwakeword with ONNX runtime for keyword detection
# Note: tflite-runtime only supports Python 3.11, but we use ONNX which works with 3.11+
RUN uv pip install --system --no-cache \
    openwakeword>=0.6.0 \
    onnxruntime>=1.16.0

# Pre-download OpenWakeWord built-in models during build
# This avoids delays on first run and ensures models are available
RUN python3 -c "from openwakeword import Model; Model(wakeword_models=['hey_jarvis', 'hey_mycroft'], inference_framework='onnx')" || echo "Model download completed with warnings"

# Create directories for wake word models
RUN mkdir -p /app/wakeword_models/built-in /app/wakeword_models/custom

# Copy source code
COPY src/ /app/src/

CMD ["python3", "src/agent/main.py"]