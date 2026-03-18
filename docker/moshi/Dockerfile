# ==========================================
# Stage 1: Builder
# ==========================================
FROM nvidia/cuda:12.1.1-devel-ubuntu22.04 AS builder

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    git \
    build-essential \
    pkg-config \
    libssl-dev \
    cmake \
    curl \
    vim \
    ngrep \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*

# Install Rust toolchain
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
ENV PATH="/root/.cargo/bin:${PATH}"

WORKDIR /build

# Clone the official Kyutai repository
RUN git clone https://github.com/kyutai-labs/moshi.git .

WORKDIR /build/rust

# ⚡ CRITICAL: Force the config to bind to 0.0.0.0 instead of localhost
# so the Docker container can expose the port to your network.
RUN sed -i 's/"127.0.0.1"/"0.0.0.0"/g' moshi-backend/config-q8.json && \
    sed -i 's/"localhost"/"0.0.0.0"/g' moshi-backend/config-q8.json

# ⚡ FIX: Explicitly set the Compute Capability for the RTX A5000 (86)
# This prevents bindgen_cuda from trying to execute nvidia-smi during build.
ENV CUDA_COMPUTE_CAP=86

# Build the Rust backend with CUDA acceleration
# Note: This compilation step will take 10-15 minutes on the first build.
RUN cargo build --release --features cuda --bin moshi-backend

# ==========================================
# Stage 2: Runner
# ==========================================
FROM nvidia/cuda:12.1.1-runtime-ubuntu22.04

# 🟢 OPTIMIZATION & SSL: Keep image small, include SSL certs for WSS
RUN apt-get update && apt-get install -y --no-install-recommends \
    libssl3 \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy the compiled binary and the specific q8 (int8) configuration
COPY --from=builder /build/rust/target/release/moshi-backend /usr/local/bin/
COPY --from=builder /build/rust/moshi-backend/config-q8.json /app/config.json

ENV RUST_LOG=info
# Tell the backend to use the mounted volume for the HuggingFace cache
ENV HF_HOME=/data

EXPOSE 8998

# Start the standalone worker
# CMD ["moshi-backend", "-r", "--", "--config", "/app/config.json", "standalone"]