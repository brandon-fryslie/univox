.PHONY: help dev test docker clean logs install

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
	@echo "  make test-web-ui          Run tests with UI (host)"
	@echo "  make test-web-watch       Run tests in watch mode (host)"
	@echo ""
	@echo "🐍 Python Environment:"
	@echo "  make venv                 Create/update Python venv with uv"
	@echo "  make install-agent        Install Python dependencies"
	@echo ""
	@echo "🐳 Docker - Single Services:"
	@echo "  make docker-dev           Start web dev container only"
	@echo "  make docker-dev-build     Rebuild and start web dev only"
	@echo "  make docker-test          Run tests in container"
	@echo "  make docker-test-build    Rebuild and run tests"
	@echo "  make docker-prod          Start prod web container only"
	@echo ""
	@echo "🚀 Docker - All Services:"
	@echo "  make up-dev               Start ALL services (dev web)"
	@echo "  make up-prod              Start ALL services (prod web)"
	@echo "  make up-test              Start ALL services (test web)"
	@echo ""
	@echo "🔄 Branch Switching:"
	@echo "  make switch               Rebuild web dev after git checkout"
	@echo "  make switch-all           Rebuild web + Python deps"
	@echo ""
	@echo "🛠️  Utilities:"
	@echo "  make down                 Stop all services"
	@echo "  make down-clean           Stop all + remove containers"
	@echo "  make logs                 View all logs"
	@echo "  make logs-web             View web logs"
	@echo "  make clean-all            Stop + remove volumes"
	@echo "  make rebuild-dev          Nuclear rebuild (dev)"
	@echo "  make rebuild-prod         Nuclear rebuild (prod)"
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

docker-dev-clean:
	@echo "🧹 Cleaning and rebuilding web dev container..."
	docker compose --profile dev down univox-web-dev
	docker compose --profile dev up -d --build univox-web-dev
	@echo "✅ Web dev container rebuilt!"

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
	@echo "📊 Status:"
	@make --no-print-directory ps

up-prod:
	@echo "🚀 Starting ALL services with PROD web..."
	docker compose down --remove-orphans
	docker compose --profile prod up -d --build
	@echo "✅ All services running (prod mode)!"
	@echo ""
	@echo "📊 Status:"
	@make --no-print-directory ps

up-test:
	@echo "🚀 Starting ALL services with TEST web..."
	docker compose down --remove-orphans
	docker compose --profile test up -d --build
	@echo "✅ All services running (test mode)!"
	@echo ""
	@echo "📊 Status:"
	@make --no-print-directory ps

# Quick aliases
up: up-dev
start: up-dev
start-dev: up-dev
start-prod: up-prod

# =========================================
# Docker - Stop/Down
# =========================================
down:
	@echo "🛑 Stopping all services..."
	docker compose --profile dev --profile prod --profile test down
	@echo "✅ All services stopped!"

down-clean:
	@echo "🛑 Stopping and removing all containers..."
	docker compose --profile dev --profile prod --profile test down --remove-orphans
	@echo "✅ All containers removed!"

stop: down

# =========================================
# Branch Switching
# =========================================
switch:
	@echo "🔄 Switching branches - rebuilding web container..."
	docker compose --profile dev down univox-web-dev
	docker compose --profile dev up -d --build univox-web-dev
	@echo "✅ Web container rebuilt!"

switch-all:
	@echo "🔄 Full environment switch..."
	@echo "1️⃣  Rebuilding web container..."
	docker compose --profile dev down univox-web-dev
	docker compose --profile dev up -d --build univox-web-dev
	@echo "2️⃣  Updating Python dependencies..."
	uv sync
	@echo "✅ Environment ready!"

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

# =========================================
# Cleanup
# =========================================
clean:
	docker compose --profile dev --profile prod --profile test down --remove-orphans

clean-all:
	@echo "🧹 Removing all containers and volumes..."
	docker compose --profile dev --profile prod --profile test down -v --remove-orphans
	@echo "✅ All containers and volumes removed!"

clean-venv:
	@echo "🧹 Removing Python virtual environment..."
	rm -rf .venv
	@echo "✅ Virtual environment removed"

# =========================================
# Rebuild (Nuclear Option)
# =========================================
rebuild-dev:
	@echo "🔥 Nuclear option - full DEV rebuild..."
	docker compose --profile dev down -v --remove-orphans
	docker compose --profile dev build --no-cache
	docker compose --profile dev up -d
	@echo "✅ Full DEV rebuild complete!"

rebuild-prod:
	@echo "🔥 Nuclear option - full PROD rebuild..."
	docker compose --profile prod down -v --remove-orphans
	docker compose --profile prod build --no-cache
	docker compose --profile prod up -d
	@echo "✅ Full PROD rebuild complete!"

rebuild: rebuild-dev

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

