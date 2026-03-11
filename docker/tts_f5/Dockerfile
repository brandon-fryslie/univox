# syntax=docker/dockerfile:1

# ==============================================================================
# STAGE 1: BUILDER 
# Purpose: Compiles heavy dependencies. This stage is discarded after building
# to keep the final image size as small as possible.
# ==============================================================================
FROM python:3.10-slim AS builder

# 1. Install build-time dependencies (Git for cloning, build-essential for C++ extensions)
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y \
    git \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# 2. Inject `uv` (Ultra-fast Rust-based Python package installer)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

# 3. Create a strict Python Virtual Environment
# This allows us to cleanly copy the isolated environment to the final stage later
ENV VIRTUAL_ENV=/opt/venv
RUN /bin/uv venv $VIRTUAL_ENV
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

WORKDIR /build

# 4. Clone F5-TTS
RUN git clone https://github.com/SWivid/F5-TTS.git .

# 5. Install PyTorch and F5-TTS into the virtual environment
# We use uv caching to speed up local image rebuilds
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --no-cache-dir torch torchaudio && \
    uv pip install --no-cache-dir . fastapi uvicorn[standard] python-multipart


# ==============================================================================
# STAGE 2: RUNTIME
# Purpose: The final, lightweight production image containing only compiled code,
# runtime dependencies, and your requested diagnostic tools.
# ==============================================================================
FROM python:3.10-slim

# 1. Install Runtime & Diagnostic Tools
# - ffmpeg, libopus-dev: Required for audio processing
# - vim, ngrep, iputils-ping, net-tools: Requested networking and debugging utilities
# - plocate: The modern, performant backend for the `locate` command
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y \
    ffmpeg \
    libopus-dev \
    vim \
    ngrep \
    iputils-ping \
    net-tools \
    plocate \
    curl \
    && updatedb \
    && rm -rf /var/lib/apt/lists/*

# 2. Inherit the compiled Python Virtual Environment from the builder stage
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# 3. Prevent CPU context-switching overhead during GPU inference
ENV OMP_NUM_THREADS=1

WORKDIR /app/F5-TTS

# 4. Copy the F5-TTS source from builder (ensures relative paths/assets remain intact)
COPY --from=builder /build /app/F5-TTS

# 5. Copy the FastAPI server script
COPY server.py .

# 6. Inject the Premium Reference Audio 
# Bypasses the Whisper ASR fallback and prevents cross-lingual matrix garbling
RUN mkdir -p /app/assets
COPY life_is_around_us.wav /app/assets/default_ref.wav

# (Optional): Update the locate database one last time so it registers server.py and the WAV file
RUN updatedb

# CMD ["python", "server.py"]