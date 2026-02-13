FROM python:3.12-slim-bookworm

# 1. Install system tools + Audio/Build Dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    vim \
    net-tools \
    iproute2 \
    curl \
    build-essential \
    # ✅ FIX: Missing headers for PyAudio and PyWorld
    portaudio19-dev \
    libasound2-dev \
    libsndfile1-dev \
    iputils-ping \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# 2. Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# 3. Copy requirements
COPY pyproject.toml ./

# We explicitly create the venv and use uv pip to fill it
# The --index-strategy ensures we get the right versions for vLLM/Torch
RUN uv venv $VIRTUAL_ENV && \
    uv pip install \
    --index-strategy unsafe-best-match \
    -r pyproject.toml
    
RUN ln -sf /app/.venv/bin/python /usr/bin/python && \
    ln -sf /app/.venv/bin/python3 /usr/bin/python3

# 5. Keep the container alive forever
CMD ["tail", "-f", "/dev/null"]