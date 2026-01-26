FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# 1. Install System Dependencies (Git, SoX, Build Tools)
RUN apt-get update && apt-get install -y \
    git \
    build-essential \
    libsndfile1 \
    sox \
    libsox-dev \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 2. Clone CosyVoice with Submodules (Critical for Matcha-TTS)
RUN git clone --recursive https://github.com/FunAudioLLM/CosyVoice.git

# 3. Install Python Dependencies from the Repo
WORKDIR /app/CosyVoice
# Fix strict version requirements that break builds
RUN sed -i 's/==/>=/g' requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
RUN pip install --no-cache-dir fastapi uvicorn[standard]

# 4. Setup PYTHONPATH
# This allows "from cosyvoice.cli.cosyvoice import ..." to work
ENV PYTHONPATH="/app/CosyVoice:/app/CosyVoice/third_party/Matcha-TTS"

# 5. Copy our Server Code
# We place it inside the repo folder so it can see local files if needed
COPY server.py /app/CosyVoice/server.py

EXPOSE 9001

CMD ["python", "server.py"]
