# NOTE: no `# syntax=` frontend directive. Apple's container-builder-shim cannot
# fetch an external Dockerfile frontend and aborts the build immediately. Nothing
# here needs one — this file uses only stock Dockerfile syntax.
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
    ngrep \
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

# Install runtime dependencies only.
# libquadmath0 is deliberately absent from this list: the package is x86-only (no
# arm64 build exists, so apt aborts the build on Apple Silicon), and on amd64
# libgfortran5 pulls it in transitively anyway — naming it explicitly only broke
# arm64 while adding nothing elsewhere.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libopenblas0 \
    libgomp1 \
    libsndfile1 \
    libfftw3-double3 \
    libgfortran5 \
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

# Copy application code under its real name. It used to be renamed to server.py,
# which broke as soon as compose bind-mounted this directory over /app: the mount
# reinstated the repo's own server.py (a different app exposing only
# /ws/transcribe), so the container served neither /ready nor the
# /v1/audio/transcriptions/ws endpoint the agent and healthcheck expect.
COPY --chown=univox:univox server_optimized.py /app/server_optimized.py

# Create necessary directories with proper permissions
RUN mkdir -p /models /tmp/audio /var/log/univox && \
    chown -R univox:univox /app /models /tmp/audio /var/log/univox && \
    chmod 550 /app/server_optimized.py

# Security: Read-only root filesystem preparation
VOLUME ["/tmp", "/models"]

# Switch to non-root user
USER univox

# Labels for image metadata and compliance
LABEL org.opencontainers.image.title="UNIVOX STT Server" \
      org.opencontainers.image.description="SenseVoice-based Speech-to-Text with FastAPI" \
      org.opencontainers.image.version="3.0.0" \
      org.opencontainers.image.vendor="UNIVOX"

# Run the server
CMD ["uvicorn", "server_optimized:app", "--host", "0.0.0.0", "--port", "9090"]
