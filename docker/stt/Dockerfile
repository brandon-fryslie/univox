# syntax=docker/dockerfile:1
# ═══════════════════════════════════════════════════════════════════════════════
# UNIVOX STT SERVICE - Multi-Stage Production Build
# SenseVoice ASR with FastAPI
# ═══════════════════════════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════════════════════════
# STAGE 1: Builder - Compile dependencies and prepare environment
# ═══════════════════════════════════════════════════════════════════════════════
FROM python:3.11-slim-bookworm AS builder

# Build arguments
ARG DEBIAN_FRONTEND=noninteractive
ARG PIP_NO_CACHE_DIR=1
ARG PIP_DISABLE_PIP_VERSION_CHECK=1

# Build environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    g++ \
    gfortran \
    libopenblas-dev \
    libomp-dev \
    libsndfile1-dev \
    libffi-dev \
    libssl-dev \
    pkg-config \
    git \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create virtual environment
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Upgrade pip and install build tools
RUN pip install --upgrade pip setuptools wheel

# Copy and install requirements
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# ═══════════════════════════════════════════════════════════════════════════════
# STAGE 2: Runtime - Minimal production image
# ═══════════════════════════════════════════════════════════════════════════════
FROM python:3.11-slim-bookworm AS runtime

# Security: Create non-root user
RUN groupadd -r univox -g 1000 && \
    useradd -r -g univox -u 1000 univox -s /sbin/nologin --home-dir /app

# Install runtime dependencies only
RUN apt-get update && apt-get install -y --no-install-recommends \
    libopenblas0 \
    libgomp1 \
    libsndfile1 \
    libfftw3-double3 \
    libgfortran5 \
    libquadmath0 \
    ffmpeg \
    libavcodec59 \
    libavformat59 \
    libavutil57 \
    libavfilter8 \
    curl \
    vim \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Set working directory
WORKDIR /app

# Copy application code with proper ownership
COPY --chown=univox:univox server_optimized.py /app/server.py

# Create necessary directories with proper permissions
RUN mkdir -p /models /tmp/audio /var/log/univox && \
    chown -R univox:univox /app /models /tmp/audio /var/log/univox && \
    chmod 550 /app/server.py

# Security: Read-only root filesystem preparation
VOLUME ["/tmp", "/models"]

# Switch to non-root user
USER univox

# Environment variables - PORT 9000 to match docker-compose.yml
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PORT=9000 \
    MODEL_DIR=/models \
    MODEL_PATH=/models \
    DEVICE=cpu \
    LOG_LEVEL=INFO \
    MAX_AUDIO_DURATION=300 \
    BATCH_SIZE=1 \
    WORKERS=1 \
    STT_USE_VAD=true \
    STT_MAX_SEGMENT_MS=30000 \
    STT_MIN_SEGMENT_MS=100

# Health check - updated to port 9000
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:9000/health')" || exit 1

# Expose port 9000 to match docker-compose.yml
EXPOSE 9000

# Labels for image metadata and compliance
LABEL org.opencontainers.image.title="UNIVOX STT Server" \
      org.opencontainers.image.description="SenseVoice-based Speech-to-Text with FastAPI" \
      org.opencontainers.image.version="3.0.0" \
      org.opencontainers.image.vendor="UNIVOX"

# Run the server
CMD ["python", "server.py"]
