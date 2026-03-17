# ==============================================================================
# STAGE 1: Builder (O(1) Cache Resolution via uv sync)
# ==============================================================================
FROM python:3.12-slim-bookworm AS builder

# Install compilation headers (only needed for building wheels)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    portaudio19-dev \
    libasound2-dev \
    libsndfile1-dev \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# Enable bytecode compilation for faster runtime execution
ENV UV_COMPILE_BYTECODE=1

# ⚡ FIX: Move the venv out of /app to prevent docker-compose volume mounts from deleting it
ENV UV_PROJECT_ENVIRONMENT=/opt/venv

# ⚡ FIX: Explicitly target the tester's manifests to prevent root context bleed
# The brackets [k] act as a wildcard so Docker won't crash if uv.lock doesn't exist yet
COPY docker/tester/pyproject.toml docker/tester/uv.loc[k] ./

# ⚡ FIX: Increase timeout to 5 minutes and sync dynamically
RUN UV_HTTP_TIMEOUT=300 uv sync --no-install-project --no-dev

# ==============================================================================
# STAGE 2: Runtime (Minimal Footprint)
# ==============================================================================
FROM python:3.12-slim-bookworm

# Install ONLY the runtime shared libraries required by PortAudio/LiveKit
RUN apt-get update && apt-get install -y --no-install-recommends \
    libportaudio2 \
    libasound2 \
    libsndfile1 \
    iputils-ping \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# ⚡ FIX: Inject the uv binary into the Runtime Stage so it is available via bash
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# ⚡ FIX: Copy the safe virtual environment from the builder
COPY --from=builder /opt/venv /opt/venv

# ⚡ FIX: Ensure src exists and is populated
COPY src /app/src
WORKDIR /app

# ⚡ FIX: Place the safe virtual environment directly on the system PATH
ENV PATH="/opt/venv/bin:$PATH"

# ⚡ FIX: Install Firefox and its required OS dependencies for Playwright
RUN python -m playwright install --with-deps firefox

# Default fallback (Overridden by docker-compose)
CMD ["tail", "-f", "/dev/null"]