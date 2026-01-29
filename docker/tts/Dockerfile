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

# Install Python 3.11 + system deps (ONNX CPU fallback is acceptable - non-fatal warning)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git curl wget \
    python3.11 python3.11-venv python3.11-dev \
    libsndfile1 libsndfile1-dev libopenblas-dev libgomp1 \
    ffmpeg libgl1 libglib2.0-0 \
    cmake build-essential \
    # 🔧 CRITICAL: cuDNN required for ONNX GPU (TensorRT optional - causes build failures)
    libcudnn8=8.9.7.29-1+cuda12.2 \
    libcudnn8-dev=8.9.7.29-1+cuda12.2 && \
    rm -rf /var/lib/apt/lists/*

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

# Create Python 3.11 venv (uv handles pip installation automatically when used correctly)
RUN uv venv /home/appuser/venv --python 3.11

# Install torch FIRST with cu121 wheels (using uv pip WITH venv activation)
RUN . /home/appuser/venv/bin/activate && \
    uv pip install --no-cache-dir \
        "torch==2.3.1" "torchaudio==2.3.1" "torchvision==0.18.1" \
        --index-url https://download.pytorch.org/whl/cu121 && \
    echo "✅ Torch 2.3.1+cu121 installed"

# Install ALL dependencies (single command with venv activation)
COPY --chown=appuser:appuser requirements.txt ./
RUN --mount=type=cache,target=/home/appuser/.cache/uv,uid=1000,gid=1000 \
    --mount=type=cache,target=/home/appuser/.cache/huggingface,uid=1000,gid=1000 \
    . /home/appuser/venv/bin/activate && \
    uv pip install --no-cache-dir -r requirements.txt && \
    echo "✅ All dependencies installed"

# 🔥 PURGE MODELSCOPE (simple single-line command)
RUN . /home/appuser/venv/bin/activate && \
    uv pip uninstall -y modelscope modelscope-hub modelscope-utils 2>/dev/null || echo "✅ ModelScope not installed (good!)"

# VERIFY ModelScope is absent (with venv activation)
RUN . /home/appuser/venv/bin/activate && \
    python -c "import importlib.util; assert importlib.util.find_spec('modelscope') is None; print('✅ ModelScope absent')"

# Verification: Torch installed (CUDA check happens at runtime via HEALTHCHECK)
RUN . /home/appuser/venv/bin/activate && \
    python -c "import torch; print(f'✅ Torch {torch.__version__} installed')"

RUN . /home/appuser/venv/bin/activate && \
    python -c "import onnxruntime; assert 'CUDAExecutionProvider' in onnxruntime.get_available_providers(); print('✅ ONNX GPU OK')"

RUN . /home/appuser/venv/bin/activate && \
    python -c "import whisper, inflect, eng_to_ipa, pypinyin, jieba; print('✅ Text processors OK')"

RUN . /home/appuser/venv/bin/activate && \
    python -c "import hyperpyyaml, kaldi_native_fbank; print(f'✅ CosyVoice core OK | kaldi_native_fbank v{kaldi_native_fbank.__version__}')"

RUN echo "✅✅✅ HF-NATIVE CosyVoice3 READY (ModelScope-free) ✅✅✅"

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# STAGE 2: Runtime layer
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
FROM deps AS runtime

# Copy CosyVoice source + matcha flow-matching module (required for 300M-SFT models)
# Matcha-TTS is a git submodule in third_party/Matcha-TTS - must initialize submodules
RUN git clone --branch main https://github.com/FunAudioLLM/CosyVoice.git /tmp/cosyvoice && \
    cd /tmp/cosyvoice && git submodule update --init --recursive && \
    cp -r /tmp/cosyvoice/cosyvoice /home/appuser/venv/lib/python3.*/site-packages/ && \
    cp -r /tmp/cosyvoice/third_party/Matcha-TTS/matcha /home/appuser/venv/lib/python3.*/site-packages/ && \
    rm -rf /tmp/cosyvoice && \
    echo "✅ CosyVoice + matcha source installed"

COPY --chown=appuser:appuser server.py ./

HEALTHCHECK --interval=30s --timeout=15s --start-period=60s --retries=3 \
    CMD . /home/appuser/venv/bin/activate && python -c "import torch; exit(0 if torch.cuda.is_available() else 1)"

EXPOSE 9090
ENTRYPOINT ["/home/appuser/venv/bin/python", "server.py"]
