FROM python:3.10-slim

# 1. Install System Deps
RUN apt-get update && apt-get install -y \
    git build-essential ffmpeg wget \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 2. Clone F5-TTS
RUN git clone https://github.com/SWivid/F5-TTS.git
WORKDIR /app/F5-TTS

# 3. Install Torch First (Prevents timeout)
RUN pip install --no-cache-dir --default-timeout=1000 torch torchaudio

# 4. Install Repo & Deps
RUN pip install --no-cache-dir .
RUN pip install --no-cache-dir fastapi uvicorn[standard] python-multipart

# 5. Copy Server
COPY server.py .

# --- FIX: Find ANY valid wav in the repo, or download fallback ---
RUN (find /app/F5-TTS -name "*.wav" | head -n 1 | xargs -I {} cp {} /app/ref_fallback.wav) || \
    wget -O /app/ref_fallback.wav https://www2.cs.uic.edu/~i101/SoundFiles/preamble10.wav

EXPOSE 9090
CMD ["python", "server.py"]
