FROM python:3.10-slim

# Install ffmpeg (Required for ChatTTS)
RUN apt-get update && apt-get install -y ffmpeg git && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .

EXPOSE 9090
CMD ["python", "server.py"]
