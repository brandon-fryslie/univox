FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    portaudio19-dev \
    python3-dev \
    curl \
    vim \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*

# ✅ NUCLEAR OPTION: Upgrade pip first
RUN pip install --upgrade pip

# ✅ INSTALL PIPECAT EXPLICITLY
# We specify the extras [silero,openai,livekit] to ensure VAD files are downloaded
RUN pip install --no-cache-dir \
    "pipecat-ai[silero,openai,livekit]" \
    livekit-api \
    python-dotenv \
    loguru \
    aiohttp

COPY src/ /app/src/

CMD ["python3", "src/agent/main.py"]