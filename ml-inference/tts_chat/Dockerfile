# syntax=docker/dockerfile:1
FROM pytorch/pytorch:2.1.0-cuda11.8-cudnn8-runtime

WORKDIR /app

# Install system dependencies
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y \
    git \
    vim \
    net-tools \
    libopus-dev \
    build-essential \
    libsndfile1 \
    ffmpeg \
    curl \
    vim \
    ngrep \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*

# Create and activate a virtual environment
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# 1. Install uv (if you haven't already in this stage)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

# 2. Install Torch with Caching + Speed
# --python /opt/venv: Tells uv exactly where to install (no need to type full paths)
# --mount: Keeps the downloaded wheels on your hard drive for the next build
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --python /opt/venv \
    "torch==2.1.0" \
    "torchaudio==2.1.0" \
    --index-url https://download.pytorch.org/whl/cu118

RUN /opt/venv/bin/pip install --no-cache-dir \
    transformers==4.46.3 \
    ChatTTS \
    fastapi \
    uvicorn[standard] \
    pydantic \
    numpy \
    vector_quantize_pytorch \
    vocos \
    ipython \
    soundfile \
    librosa

COPY server.py /app/server.py

CMD ["/opt/venv/bin/python", "server.py"]
