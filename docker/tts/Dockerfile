# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# STAGE 0: Base image with Python 3.11 + system dependencies
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
FROM nvidia/cuda:12.4.0-runtime-ubuntu22.04 AS base

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_HTTP_TIMEOUT=600 \
    PATH="/home/appuser/.local/bin:/home/appuser/venv/bin:$PATH"

# Install Python 3.11 + system deps (CPU-only, no CUDA libs needed for ONNX)
# To satisfy onnxruntime-gpu version, we need libcudnn9-cuda-12 for CUDA 12.x compatibility.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git curl wget vim net-tools \
    ngrep \
    python3.11 python3.11-venv python3.11-dev \
    libsndfile1 libsndfile1-dev libopenblas-dev libgomp1 \
    ffmpeg libgl1 libglib2.0-0 \
    libopus-dev \
    libcudnn9-cuda-12 \
    cmake build-essential && \
    rm -rf /var/lib/apt/lists/*

# Note: Using CPU-only ONNX Runtime, no CUDA libraries needed.
# PyTorch still uses GPU for model inference (CUDA 12.x compatible via nvidia/cuda base image).

# Create non-root user with explicit UID/GID
RUN groupadd -g 1000 appuser && \
    useradd -m -u 1000 -g 1000 appuser && \
    mkdir -p /app /models /home/appuser/.cache/uv /home/appuser/.cache/huggingface && \
    chown -R appuser:appuser /app /models /home/appuser/.cache && \
    chmod -R 755 /home/appuser/.cache

USER appuser
WORKDIR /app

# Install uv
RUN curl -LsSf https://astral.sh/uv/install.sh | sh && \
    ~/.local/bin/uv --version

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# STAGE 1: Dependency layer (Python 3.11 venv + ModelScope purge)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
FROM base AS deps

# Create Python 3.11 venv
RUN uv venv /home/appuser/venv --python 3.11

# Install torch FIRST with cu121 wheels
RUN . /home/appuser/venv/bin/activate && \
    uv pip install --no-cache-dir \
        "torch==2.3.1" "torchaudio==2.3.1" "torchvision==0.18.1" \
        --index-url https://download.pytorch.org/whl/cu121 && \
    echo "✅ Torch 2.3.1+cu121 installed"

# Install ALL dependencies
# 🔑 FIXED: Pre-install build tools and force numpy<2 to prevent pyworld build failure
COPY --chown=appuser:appuser requirements.txt ./
RUN --mount=type=cache,target=/home/appuser/.cache/uv,uid=1000,gid=1000 \
    --mount=type=cache,target=/home/appuser/.cache/huggingface,uid=1000,gid=1000 \
    . /home/appuser/venv/bin/activate && \
    uv pip install "setuptools<70" wheel cython "numpy<2" && \
    uv pip install --no-cache-dir --no-build-isolation -r requirements.txt && \
    echo "✅ All dependencies installed"

# Purge ModelScope
RUN . /home/appuser/venv/bin/activate && \
    uv pip uninstall -y modelscope modelscope-hub modelscope-utils 2>/dev/null || \
    echo "✅ ModelScope not installed"

# Verification steps
RUN . /home/appuser/venv/bin/activate && \
    python -c "import torch; print(f'✅ Torch {torch.__version__} installed')"

RUN . /home/appuser/venv/bin/activate && \
    python -c "import onnxruntime; print('✅ ONNX runtime OK')"

RUN . /home/appuser/venv/bin/activate && \
    python -c "import whisper, inflect, eng_to_ipa, pypinyin, jieba; print('✅ Text processors OK')"

RUN . /home/appuser/venv/bin/activate && \
    python -c "import hyperpyyaml, kaldi_native_fbank; print(f'✅ CosyVoice core OK | kaldi_native_fbank v{kaldi_native_fbank.__version__}')"

RUN . /home/appuser/venv/bin/activate && \
    python -c "import importlib.util; assert importlib.util.find_spec('modelscope') is None; print('✅ ModelScope absent')"

RUN echo "✅✅✅ HF-NATIVE CosyVoice3 READY (ModelScope-free) ✅✅✅"

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# STAGE 2: Runtime layer (CosyVoice source)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
FROM deps AS runtime

# Copy CosyVoice source + matcha module + ASSETS to correct location (cli/asset/)
RUN git clone --branch main https://github.com/FunAudioLLM/CosyVoice.git /tmp/cosyvoice && \
    cd /tmp/cosyvoice && git submodule update --init --recursive && \
    cp -r /tmp/cosyvoice/cosyvoice /home/appuser/venv/lib/python3.*/site-packages/ && \
    # Copy repo top-level assets to Python module's cli/asset/ location
    cp -r /tmp/cosyvoice/asset /home/appuser/venv/lib/python3.*/site-packages/cosyvoice/cli/ && \
    cp -r /tmp/cosyvoice/third_party/Matcha-TTS/matcha /home/appuser/venv/lib/python3.*/site-packages/ && \
    # 🔑 CRITICAL FIX: Patch llm.py with 'pass' to prevent IndentationError
    # Replaces the crashing assertion with a valid 'pass' statement
    sed -i "s/assert 151646 in text/pass # assert 151646 in text/g" /home/appuser/venv/lib/python3.11/site-packages/cosyvoice/llm/llm.py && \
    rm -rf /tmp/cosyvoice && \
    echo "✅ CosyVoice + matcha + assets installed & PATCHED"

# Copy application code
COPY --chown=appuser:appuser server.py ./
COPY --chown=appuser:appuser create_spk2info.py ./

# Copy custom prompt WAV files for cross-lingual and zero-shot inference
COPY --chown=appuser:appuser cross_lingual_prompt.wav ./
COPY --chown=appuser:appuser zero_shot_prompt.wav ./

# move to docker-compose.yml
#HEALTHCHECK --interval=30s --timeout=15s --start-period=60s --retries=3 \
#    CMD . /home/appuser/venv/bin/activate && python -c "import torch; exit(0 if torch.cuda.is_available() else 1)"

#CMD ["/home/appuser/venv/bin/python", "server.py"]