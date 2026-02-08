# Use a lightweight Python image
FROM python:3.11-slim

# Set working directory
WORKDIR /app

# ✅ INSTALL MAINTENANCE TOOLS
# curl: for testing API endpoints
# vim: for editing files inside container
# net-tools: gives you 'netstat' to check ports
# iputils-ping: allows 'ping' to check connectivity
RUN apt-get update && apt-get install -y \
    curl \
    vim \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*

# Install Python Libraries
RUN pip install --no-cache-dir \
    fastapi \
    uvicorn \
    python-dotenv \
    livekit-api \
    python-multipart

# Copy source code
COPY src/ /app/src/

# Default command
CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]