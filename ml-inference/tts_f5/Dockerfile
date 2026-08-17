# NOTE: no `# syntax=` frontend directive — Apple's container-builder-shim cannot
# fetch an external Dockerfile frontend. `RUN --mount` below is supported by the
# built-in BuildKit frontend, so nothing here needs one.

# ==============================================================================
# STAGE 1: BUILDER
# Purpose: Compiles heavy dependencies. We use Python 3.12 for massive 
# asyncio performance improvements and interpreter speedups.
# ==============================================================================
FROM python:3.12-slim AS builder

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

# 5. Install PyTorch from a prebuilt wheel index (never from source).
# The CUDA 12.1 index publishes amd64 wheels only, so on arm64 it resolves to
# nothing and the build dies. The architecture selects the index *value*; the
# install command itself is identical either way.
ARG TARGETARCH
RUN --mount=type=cache,target=/root/.cache/uv \
    case "$TARGETARCH" in \
      arm64) TORCH_INDEX=https://pypi.org/simple ;; \
      *)     TORCH_INDEX=https://download.pytorch.org/whl/cu121 ;; \
    esac && \
    uv pip install --no-cache-dir torch torchaudio --index-url "$TORCH_INDEX"

# 6. Install F5-TTS and Server Dependencies into the virtual environment
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --no-cache-dir . fastapi uvicorn[standard] python-multipart


# ==============================================================================
# STAGE 2: RUNTIME
# Purpose: The final, lightweight production image containing only compiled code,
# runtime dependencies, and your requested diagnostic tools.
# ==============================================================================
FROM python:3.12-slim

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

CMD ["python", "server.py"]