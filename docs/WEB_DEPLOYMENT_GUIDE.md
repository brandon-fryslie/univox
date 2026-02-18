# Univox Web Deployment Guide

This guide covers deploying the Univox Next.js 14 PWA through Docker Compose with proper logging, log rotation, and environment configuration.

## Table of Contents

1. [Overview](#overview)
2. [Docker Compose Configuration](#docker-compose-configuration)
3. [Environment Variables](#environment-variables)
4. [Logging & Log Rotation](#logging--log-rotation)
5. [Deployment Steps](#deployment-steps)
6. [Log Management](#log-management)
7. [Troubleshooting](#troubleshooting)

## Overview

The Univox web application is a Next.js 14 Progressive Web App (PWA) with:
- **Static Export**: Built as static HTML/JS files for optimal performance
- **Calm Tech Design**: Sage greens, sand beiges, and slate grays
- **Responsive Navigation**: Sidebar (desktop) + Bottom tab bar (mobile)
- **LiveKit Integration**: Voice call functionality with wake word detection
- **PWA Features**: Offline support, manifest.json, mobile-optimized viewport

## Docker Compose Configuration

### Web Service (`univox-web`)

```yaml
univox-web:
  build: 
    context: ./src/web
    dockerfile: ../../docker/web/Dockerfile
    target: runner
  container_name: univox-web
  ports:
    - "${WEB_PORT:-3000}:3000"
  environment:
    - NODE_ENV=production
    - NEXT_TELEMETRY_DISABLED=1
    - NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL:-http://localhost:8080}
    - NEXT_PUBLIC_LIVEKIT_URL=${NEXT_PUBLIC_LIVEKIT_URL:-ws://localhost:7880}
  command: serve -s dist -l 3000 --no-clipboard
```

**Key Features:**
- **Multi-stage build**: Uses `target: runner` for production-optimized image
- **Static export**: Serves pre-built files from `dist/` using `serve`
- **Health checks**: HTTP health check on port 3000
- **Network isolation**: Connects via `univox-net` Docker network

### Build Context

The web service uses a specific build context:
- **Context**: `./src/web` (Next.js project root)
- **Dockerfile**: Relative path `../../docker/web/Dockerfile`
- **Target**: `runner` stage for production

## Environment Variables

### Web Frontend Variables (in .env)

| Variable | Default | Description |
|----------|---------|-------------|
| `WEB_PORT` | 3000 | External port for the web server |
| `NEXT_PUBLIC_API_URL` | http://localhost:8080 | Backend API URL (browser-accessible) |
| `NEXT_PUBLIC_LIVEKIT_URL` | ws://localhost:7880 | LiveKit WebSocket URL |
| `NEXT_PUBLIC_APP_NAME` | Univox | Application name displayed in UI |
| `NEXT_PUBLIC_APP_VERSION` | 1.0.0 | Version string for cache busting |

### Service Log Levels

| Variable | Default | Options | Description |
|----------|---------|---------|-------------|
| `AGENT_LOG_LEVEL` | INFO | DEBUG, INFO, WARNING, ERROR | AI agent service verbosity |
| `API_LOG_LEVEL` | INFO | DEBUG, INFO, WARNING, ERROR | Backend API service verbosity |
| `LIVEKIT_LOG_LEVEL` | INFO | DEBUG, INFO, WARNING, ERROR | LiveKit SFU server verbosity |
| `WEB_LOG_LEVEL` | INFO | DEBUG, INFO, WARNING, ERROR | Web frontend (client-side) |
| `STT_LOG_LEVEL` | INFO | DEBUG, INFO, WARNING, ERROR | Speech-to-text service |
| `TTS_LOG_LEVEL` | INFO | DEBUG, INFO, WARNING, ERROR | Text-to-speech service |
| `TTS_F5_LOG_LEVEL` | DEBUG | DEBUG, INFO, WARNING, ERROR | F5-TTS service |
| `TTS_CHAT_LOG_LEVEL` | DEBUG | DEBUG, INFO, WARNING, ERROR | ChatTTS service |

### Log Rotation Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `AGENT_LOG_MAX_SIZE` | 50m | Maximum size per log file |
| `AGENT_LOG_MAX_FILES` | 5 | Number of log files to retain |
| `API_LOG_MAX_SIZE` | 20m | Maximum size per log file |
| `API_LOG_MAX_FILES` | 3 | Number of log files to retain |
| (Similar for all services) | | |

## Logging & Log Rotation

### Docker Logging Driver

All services use the `json-file` logging driver with rotation:

```yaml
logging:
  driver: "json-file"
  options:
    max-size: "50m"      # Rotate after 50MB
    max-file: "5"        # Keep 5 rotated files
    labels: "service_name,agent"  # For log filtering
```

### Log Files Location

Logs are stored in Docker volumes by default:
- `agent_logs` → `/app/logs` in agent container
- `api_logs` → `/app/logs` in API container
- `livekit_logs` → `/logs` in LiveKit container
- `web_logs` → Access logs from serve
- `stt_logs` → STT service logs
- `tts_logs` → TTS service logs

### Viewing Logs

```bash
# View all logs
docker compose logs

# View specific service logs
docker compose logs univox-web
docker compose logs univox-agent
docker compose logs livekit

# Follow logs in real-time
docker compose logs -f univox-web

# View with timestamps
docker compose logs -t univox-agent
```

### Log Rotation Maintenance

Docker automatically rotates logs based on `max-size` and `max-file` settings. To manually clean up:

```bash
# Clear all logs (containers must be running)
docker compose logs --tail 0 > /dev/null

# Or use log rotation with dockerd configuration
# Edit /etc/docker/daemon.json for global settings
```

## Deployment Steps

### 1. Environment Setup

Ensure your `.env` file has all required variables:

```bash
# Copy example environment file (if exists)
cp .env.example .env

# Edit .env with your settings
vim .env
```

Required minimum configuration:
```env
# Core settings
WEB_PORT=3000
API_PORT=8080
LIVEKIT_PORT=7880

# URLs
NEXT_PUBLIC_API_URL=http://localhost:8080
NEXT_PUBLIC_LIVEKIT_URL=ws://localhost:7880
LIVEKIT_URL=ws://univox-livekit:7880

# Keys
LIVEKIT_API_KEY=your-api-key
LIVEKIT_API_SECRET=your-api-secret
```

### 2. Build and Start

```bash
# Build all services (including web)
docker compose build univox-web

# Start all services
docker compose up -d

# Or build and start in one command
docker compose up -d --build
```

### 3. Verify Deployment

```bash
# Check service status
docker compose ps

# Check web service health
curl http://localhost:3000

# View web logs
docker compose logs univox-web
```

### 4. Access the Application

- **Web UI**: http://localhost:3000
- **API Docs**: http://localhost:8080/docs (if available)
- **LiveKit**: ws://localhost:7880

## Log Management

### Centralized Logging (Optional)

To enable centralized logging with Fluentd:

1. Uncomment the fluentd service in `docker-compose.yml`
2. Create `config/fluentd.conf`:
```
<source>
  @type forward
  port 24224
  bind 0.0.0.0
</source>

<match **>
  @type file
  path /fluentd/log/univox
  append true
  <format>
    @type json
  </format>
  <buffer>
    timekey 1d
    timekey_use_utc true
    timekey_zone +0000
  </buffer>
</match>
```
3. Set `FLUENTD_ENABLED=true` in `.env`
4. Update logging driver to `fluentd` in compose file

### Log Export

```bash
# Export logs to file
docker compose logs univox-web > web_logs_$(date +%Y%m%d).txt

# Export all services logs
docker compose logs > all_logs_$(date +%Y%m%d).txt

# Export with timestamps
docker compose logs -t > all_logs_with_timestamps_$(date +%Y%m%d).txt
```

### Persistent Log Storage

For production, mount logs to host directories:

```yaml
# In docker-compose.yml, add to each service:
volumes:
  - ${HOST_LOGS_DIR}/agent:/app/logs
```

And in `.env`:
```env
HOST_LOGS_DIR=/var/log/univox
```

## Troubleshooting

### Web Service Won't Start

```bash
# Check for port conflicts
docker compose logs univox-web

# Verify build succeeded
docker compose build univox-web --no-cache

# Check dist folder exists
docker compose exec univox-web ls -la dist/
```

### LiveKit Connection Issues

```bash
# Check LiveKit logs
docker compose logs livekit

# Verify LiveKit is healthy
curl http://localhost:7880

# Check network connectivity
docker compose exec univox-web ping livekit
```

### Log Files Too Large

```bash
# Check log sizes
docker system df -v

# Clean up logs
docker compose down
docker volume prune  # Warning: removes unused volumes

# Or configure smaller max-size in .env
AGENT_LOG_MAX_SIZE=10m
AGENT_LOG_MAX_FILES=3
```

### Environment Variables Not Applied

```bash
# Reload environment
docker compose down
docker compose up -d

# Verify variables in container
docker compose exec univox-web env | grep NEXT_PUBLIC
```

## Configuration Summary

### Files Modified

1. **docker-compose.yml**: Added logging configuration, log volumes, web service updates
2. **.env**: Added web configuration and logging variables
3. **docker/web/Dockerfile**: Multi-stage build for static export
4. **src/web/**: Next.js 14 PWA with Calm Tech design

### Services with Logging

- `univox-web` (10MB, 3 files)
- `univox-agent` (50MB, 5 files)
- `univox-api` (20MB, 3 files)
- `livekit` (50MB, 5 files)
- `stt-sensevoice` (50MB, 5 files)
- `tts-cosyvoice` (50MB, 5 files)
- `tts-f5` (20MB, 3 files)
- `tts-chat` (20MB, 3 files)
- `univox-tester` (10MB, 3 files)

### Persistent Volumes

- `redis_data` - Redis persistence
- `postgres_data` - PostgreSQL data
- `*_logs` - Service-specific log directories

---

For additional support, check the main project documentation or open an issue.
