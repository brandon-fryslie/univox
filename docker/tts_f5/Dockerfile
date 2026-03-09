# syntax=docker/dockerfile:1
FROM python:3.10-slim

# 1. Install System Deps
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y \
    curl \
    vim \
    net-tools \
    ngrep \
    iputils-ping \
    libopus-dev \
    git build-essential ffmpeg wget \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 2. Clone F5-TTS
RUN git clone https://github.com/SWivid/F5-TTS.git
WORKDIR /app/F5-TTS

# 3. Install Torch First (Prevents timeout)
# 4. Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

# 5. Use uv to install (it's way faster)
# Note: --system installs into the container's global python, which is fine for Docker
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --system --no-cache-dir torch torchaudio

# 6. Install Repo & Deps
RUN uv pip install --system --no-cache-dir .
RUN uv pip install  --system --no-cache-dir fastapi uvicorn[standard] python-multipart

# 7. ⚡ OPTIMIZATION: Prevent CPU context-switching overhead during GPU inference
ENV OMP_NUM_THREADS=1

# 8. Copy Server
COPY server.py .

# --- FIX: Find ANY valid wav in the repo, or download fallback ---
RUN (find /app/F5-TTS -name "*.wav" | head -n 1 | xargs -I {} cp {} /app/ref_fallback.wav) || \
    wget -O /app/ref_fallback.wav https://www2.cs.uic.edu/~i101/SoundFiles/preamble10.wav

# CMD ["python", "server.py"]
