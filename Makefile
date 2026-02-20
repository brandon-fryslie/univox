.PHONY: help dev test docker clean logs install switch

# =========================================
# Configuration
# =========================================
# Define all available services for easy management
SERVICES_WEB := univox-web-dev univox-web-test univox-web
SERVICES_INFRA := redis postgres livekit
SERVICES_AI := univox-agent stt-sensevoice tts-cosyvoice
SERVICES_API := univox-api
SERVICES_ALL := $(SERVICES_INFRA) $(SERVICES_AI) $(SERVICES_API) $(SERVICES_WEB)

# =========================================
# Help
# =========================================
help:
	@echo "Univox Development Commands"
	@echo "==========================="
	@echo ""
	@echo "📦 Development (Host):"
	@echo "  make dev-web              Start Next.js dev server (host)"
	@echo "  make dev-agent            Start Python agent (host)"
	@echo "  make test-web             Run web tests (host)"
	@echo ""
	@echo "🐍 Python Environment:"
	@echo "  make venv                 Create/update Python venv with uv"
	@echo "  make install-agent        Install Python dependencies"
	@echo ""
	@echo "🐳 Docker - Single Services:"
	@echo "  make docker-dev           Start web dev container only"
	@echo "  make docker-dev-build     Rebuild and start web dev only"
	@echo "  make docker-test          Run web tests in container"
	@echo ""
	@echo "🚀 Docker - All Services:"
	@echo "  make up-dev               Start ALL services (dev profile)"
	@echo "  make up-prod              Start ALL services (prod profile)"
	@echo "  make up-infra             Start only infrastructure (redis, postgres, livekit)"
	@echo "  make up-ai                Start only AI services (agent, stt, tts)"
	@echo ""
	@echo "🔄 Branch Switching:"
	@echo "  make switch               Interactive switch (choose service)"
	@echo "  make switch-web-dev       Rebuild web-dev only"
	@echo "  make switch-agent         Rebuild agent only"
	@echo "  make switch-api           Rebuild API only"
	@echo "  make switch-stt           Rebuild STT only"
	@echo "  make switch-tts           Rebuild TTS only"
	@echo "  make switch-all           Rebuild ALL services"
	@echo ""
	@echo "🔨 Rebuild Services:"
	@echo "  make rebuild              Interactive rebuild (choose service)"
	@echo "  make rebuild-web          Full clean rebuild of web"
	@echo "  make rebuild-agent        Full clean rebuild of agent"
	@echo "  make rebuild-api          Full clean rebuild of API"
	@echo "  make rebuild-stt          Full clean rebuild of STT"
	@echo "  make rebuild-tts          Full clean rebuild of TTS"
	@echo "  make rebuild-all-dev      Nuclear rebuild ALL (dev profile)"
	@echo "  make rebuild-all-prod     Nuclear rebuild ALL (prod profile)"
	@echo ""
	@echo "🛑 Stop Services:"
	@echo "  make down                 Stop all services"
	@echo "  make down-web             Stop web services only"
	@echo "  make down-agent           Stop agent only"
	@echo "  make down-api             Stop API only"
	@echo "  make down-infra           Stop infrastructure only"
	@echo ""
	@echo "📊 Logs:"
	@echo "  make logs                 View all logs"
	@echo "  make logs-web             View web logs"
	@echo "  make logs-agent           View agent logs"
	@echo "  make logs-api             View API logs"
	@echo "  make logs-stt             View STT logs"
	@echo "  make logs-tts             View TTS logs"
	@echo "  make logs-livekit         View LiveKit logs"
	@echo ""
	@echo "🧹 Cleanup:"
	@echo "  make clean                Stop all containers"
	@echo "  make clean-all            Stop all + remove volumes"
	@echo "  make clean-cache          Clean Next.js caches"
	@echo ""
	@echo "📊 Status:"
	@echo "  make ps                   Show running containers"
	@echo "  make status               Show detailed status"

# =========================================
# Development (Host)
# =========================================
dev-web:
	cd src/web && npm install && npm run dev

dev-agent:
	@if [ ! -d .venv ]; then \
		echo "⚠️  Virtual environment not found. Creating..."; \
		uv venv; \
		uv sync; \
	fi
	@echo "🚀 Starting agent..."
	. .venv/bin/activate && python3 src/agent/worker.py dev

test-web:
	cd src/web && npm test

test-web-ui:
	cd src/web && npm run test:ui

test-web-watch:
	cd src/web && npm run test:watch

# =========================================
# Python Environment (UV)
# =========================================
venv:
	@echo "🐍 Setting up Python virtual environment with uv..."
	uv venv
	uv sync
	@echo "✅ Virtual environment ready!"
	@echo ""
	@echo "💡 To activate, run:"
	@echo "    source .venv/bin/activate"

install-agent:
	@if [ ! -d .venv ]; then \
		echo "⚠️  Virtual environment not found. Creating..."; \
		uv venv; \
	fi
	uv sync
	@echo "✅ Python dependencies installed!"

install-python: install-agent

# =========================================
# Docker - Single Services
# =========================================
docker-dev:
	docker compose --profile dev up univox-web-dev

docker-dev-build:
	@echo "🔨 Building and starting web dev container..."
	docker compose --profile dev up -d --build univox-web-dev
	@echo "✅ Web dev container ready!"

docker-test:
	docker compose --profile test run --rm univox-web-test

docker-test-build:
	docker compose --profile test run --rm --build univox-web-test

docker-prod:
	docker compose --profile prod up univox-web

docker-prod-build:
	@echo "🔨 Building and starting prod web container..."
	docker compose --profile prod up -d --build univox-web
	@echo "✅ Prod web container ready!"

# =========================================
# Docker - All Services
# =========================================
up-dev:
	@echo "🚀 Starting ALL services with DEV web..."
	docker compose down --remove-orphans
	docker compose --profile dev up -d --build
	@echo "✅ All services running (dev mode)!"
	@echo ""
	@make --no-print-directory ps

up-prod:
	@echo "🚀 Starting ALL services with PROD web..."
	docker compose down --remove-orphans
	docker compose --profile prod up -d --build
	@echo "✅ All services running (prod mode)!"
	@echo ""
	@make --no-print-directory ps

up-test:
	@echo "🚀 Starting ALL services with TEST web..."
	docker compose down --remove-orphans
	docker compose --profile test up -d --build
	@echo "✅ All services running (test mode)!"
	@echo ""
	@make --no-print-directory ps

up-infra:
	@echo "🚀 Starting infrastructure services only..."
	docker compose up -d redis postgres livekit
	@echo "✅ Infrastructure services running!"

up-ai:
	@echo "🚀 Starting AI services only..."
	docker compose up -d univox-agent stt-sensevoice tts-cosyvoice
	@echo "✅ AI services running!"

# Quick aliases
up: up-dev
start: up-dev

# =========================================
# Branch Switching - Interactive
# =========================================
switch:
	@echo "🔄 Which service do you want to rebuild?"
	@echo ""
	@echo "  [1] web      - Web frontend (Next.js)"
	@echo "  [2] agent    - AI Agent"
	@echo "  [3] api      - Backend API"
	@echo "  [4] stt      - Speech-to-Text"
	@echo "  [5] tts      - Text-to-Speech"
	@echo "  [6] all      - All services"
	@echo "  [0] cancel   - Cancel"
	@echo ""
	@read -p "Enter choice [0-6]: " choice; \
	case $$choice in \
		1) make switch-web-dev ;; \
		2) make switch-agent ;; \
		3) make switch-api ;; \
		4) make switch-stt ;; \
		5) make switch-tts ;; \
		6) make switch-all ;; \
		0) echo "Cancelled." ;; \
		*) echo "Invalid choice." ;; \
	esac

switch-web-dev:
	@echo "🔄 Rebuilding web service..."
	docker compose --profile dev down univox-web-dev
	docker compose --profile dev up -d --build univox-web-dev
	@echo "✅ Web service rebuilt!"

switch-agent:
	@echo "🔄 Rebuilding agent service..."
	docker compose down univox-agent
	docker compose up -d --build univox-agent
	@echo "✅ Agent service rebuilt!"

switch-api:
	@echo "🔄 Rebuilding API service..."
	docker compose down univox-api
	docker compose up -d --build univox-api
	@echo "✅ API service rebuilt!"

switch-stt:
	@echo "🔄 Rebuilding STT service..."
	docker compose down stt-sensevoice
	docker compose up -d --build stt-sensevoice
	@echo "✅ STT service rebuilt!"

switch-tts:
	@echo "🔄 Rebuilding TTS service..."
	docker compose down tts-cosyvoice
	docker compose up -d --build tts-cosyvoice
	@echo "✅ TTS service rebuilt!"

switch-all:
	@echo "🔄 Rebuilding ALL services..."
	@echo "1️⃣  Stopping all services..."
	docker compose --profile dev down
	@echo "2️⃣  Updating Python dependencies..."
	uv sync
	@echo "3️⃣  Rebuilding all containers..."
	docker compose --profile dev up -d --build
	@echo "✅ All services rebuilt!"

# =========================================
# Rebuild Services - Interactive
# =========================================
rebuild:
	@echo "🔥 Which service do you want to FULLY rebuild (no cache)?"
	@echo ""
	@echo "  [1] web      - Web frontend"
	@echo "  [2] agent    - AI Agent"
	@echo "  [3] api      - Backend API"
	@echo "  [4] stt      - Speech-to-Text"
	@echo "  [5] tts      - Text-to-Speech"
	@echo "  [6] all-dev  - All services (dev)"
	@echo "  [7] all-prod - All services (prod)"
	@echo "  [0] cancel   - Cancel"
	@echo ""
	@read -p "Enter choice [0-7]: " choice; \
	case $$choice in \
		1) make rebuild-web ;; \
		2) make rebuild-agent ;; \
		3) make rebuild-api ;; \
		4) make rebuild-stt ;; \
		5) make rebuild-tts ;; \
		6) make rebuild-all-dev ;; \
		7) make rebuild-all-prod ;; \
		0) echo "Cancelled." ;; \
		*) echo "Invalid choice." ;; \
	esac

rebuild-web:
	@echo "🔥 Full clean rebuild of web service..."
	docker compose --profile dev down -v univox-web-dev
	cd src/web && sudo rm -rf .next dist dist-new out node_modules/.cache
	docker compose --profile dev build --no-cache univox-web-dev
	docker compose --profile dev up -d univox-web-dev
	@echo "✅ Web service fully rebuilt!"

rebuild-agent:
	@echo "🔥 Full clean rebuild of agent service..."
	docker compose down -v univox-agent
	docker compose build --no-cache univox-agent
	docker compose up -d univox-agent
	@echo "✅ Agent service fully rebuilt!"

rebuild-api:
	@echo "🔥 Full clean rebuild of API service..."
	docker compose down -v univox-api
	docker compose build --no-cache univox-api
	docker compose up -d univox-api
	@echo "✅ API service fully rebuilt!"

rebuild-stt:
	@echo "🔥 Full clean rebuild of STT service..."
	docker compose down -v stt-sensevoice
	docker compose build --no-cache stt-sensevoice
	docker compose up -d stt-sensevoice
	@echo "✅ STT service fully rebuilt!"

rebuild-tts:
	@echo "🔥 Full clean rebuild of TTS service..."
	docker compose down -v tts-cosyvoice
	docker compose build --no-cache tts-cosyvoice
	docker compose up -d tts-cosyvoice
	@echo "✅ TTS service fully rebuilt!"

rebuild-all-dev:
	@echo "🔥 Nuclear option - full DEV rebuild of ALL services..."
	docker compose --profile dev down -v --remove-orphans
	docker compose --profile dev build --no-cache
	docker compose --profile dev up -d
	@echo "✅ Full DEV rebuild complete!"

rebuild-all-prod:
	@echo "🔥 Nuclear option - full PROD rebuild of ALL services..."
	docker compose --profile prod down -v --remove-orphans
	docker compose --profile prod build --no-cache
	docker compose --profile prod up -d
	@echo "✅ Full PROD rebuild complete!"

# =========================================
# Stop Services
# =========================================
down:
	@echo "🛑 Stopping all services..."
	docker compose --profile dev --profile prod --profile test down
	@echo "✅ All services stopped!"

down-web:
	@echo "🛑 Stopping web services..."
	docker compose --profile dev --profile prod --profile test down univox-web-dev univox-web univox-web-test
	@echo "✅ Web services stopped!"

down-agent:
	@echo "🛑 Stopping agent service..."
	docker compose down univox-agent
	@echo "✅ Agent stopped!"

down-api:
	@echo "🛑 Stopping API service..."
	docker compose down univox-api
	@echo "✅ API stopped!"

down-infra:
	@echo "🛑 Stopping infrastructure services..."
	docker compose down redis postgres livekit
	@echo "✅ Infrastructure stopped!"

down-clean:
	@echo "🛑 Stopping and removing all containers..."
	docker compose --profile dev --profile prod --profile test down --remove-orphans
	@echo "✅ All containers removed!"

stop: down

# =========================================
# Logs
# =========================================
logs:
	docker compose logs -f

logs-web:
	@docker compose --profile dev --profile prod logs -f univox-web-dev univox-web 2>/dev/null || echo "No web containers running"

logs-agent:
	docker compose logs -f univox-agent

logs-api:
	docker compose logs -f univox-api

logs-livekit:
	docker compose logs -f livekit

logs-stt:
	docker compose logs -f stt-sensevoice

logs-tts:
	docker compose logs -f tts-cosyvoice

logs-redis:
	docker compose logs -f redis

logs-postgres:
	docker compose logs -f postgres

# =========================================
# Status
# =========================================
ps:
	@docker compose ps

status:
	@echo "📊 Container Status:"
	@docker compose ps
	@echo ""
	@echo "💾 Volume Usage:"
	@docker volume ls | grep univox || echo "No volumes found"
	@echo ""
	@echo "🌐 Networks:"
	@docker network ls | grep univox || echo "No networks found"

# =========================================
# Cleanup
# =========================================
clean:
	docker compose --profile dev --profile prod --profile test down --remove-orphans

clean-all:
	@echo "🧹 Removing all containers and volumes..."
	docker compose --profile dev --profile prod --profile test down -v --remove-orphans
	@echo "✅ All containers and volumes removed!"

clean-cache:
	@echo "🧹 Cleaning Next.js caches..."
	cd src/web && sudo rm -rf .next dist dist-new out node_modules/.cache
	@echo "✅ Caches cleaned!"

clean-venv:
	@echo "🧹 Removing Python virtual environment..."
	rm -rf .venv
	@echo "✅ Virtual environment removed"

# =========================================
# Install Dependencies
# =========================================
install:
	@echo "📦 Installing all dependencies..."
	@echo "1️⃣  Installing web dependencies..."
	cd src/web && npm install
	@echo "2️⃣  Installing Python dependencies..."
	@if [ ! -d .venv ]; then uv venv; fi
	uv sync
	@echo "✅ All dependencies installed!"

install-web:
	cd src/web && npm install

# =========================================
# Verify (Test + Start Dev)
# =========================================
verify:
	@echo "🧪 Running tests..."
	docker compose --profile test run --rm --build univox-web-test
	@echo "✅ Tests passed!"
	@echo ""
	@echo "🚀 Starting dev environment..."
	docker compose --profile dev up -d --build univox-web-dev
	@echo "✅ Dev environment ready!"

# =========================================
# Shortcuts (convenience aliases)
# =========================================
dev: docker-dev-build
test: docker-test-build
prod: docker-prod-build
