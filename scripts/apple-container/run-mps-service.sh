#!/usr/bin/env bash
# Run a Univox ML inference service natively on macOS with Metal (MPS) acceleration.
#
# Why natively rather than in a container: Apple's `container` runtime boots Linux
# VMs, and Metal has no passthrough into a Linux guest — torch.backends.mps simply
# does not exist there. Running these services on the host is the only way to get
# GPU acceleration on Apple Silicon, and it costs nothing architecturally: Univox
# already treats inference as a decoupled network service, so the containerised
# agent reaches them over host.docker.internal (published by sync-hosts.py).
#
# Usage:  scripts/apple-container/run-mps-service.sh <stt|f5> [--setup-only]
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SERVICE="${1:-}"
MODE="${2:-}"

# Per-service facts. The service name selects *values*; the run procedure below is
# identical for every service, so adding one is data, not another code path.
case "$SERVICE" in
  stt-mlx)
    # Preferred STT on Apple Silicon: MLX targets Metal directly and its weights
    # come from the HuggingFace CDN (~7 MB/s here) rather than ModelScope
    # (~0.29 MB/s). Same wire contract as `stt`, so it is a drop-in on port 9000.
    SRC_DIR="$REPO/ml-inference/stt_mlx_whisper"
    VENV="$REPO/.venv-stt-mlx"
    REQS="$SRC_DIR/requirements.txt"
    EXTRA=()
    MODULE="server:app"
    PORT=9000
    ACCEL="mlx"
    ;;
  stt)
    # SenseVoice via PyTorch/MPS. Kept for parity with the CUDA deployment; the
    # ModelScope checkpoint download is extremely slow from outside China.
    SRC_DIR="$REPO/ml-inference/stt_sensevoice"
    VENV="$REPO/.venv-stt-mps"
    REQS="$SRC_DIR/requirements.txt"
    EXTRA=()
    MODULE="server_optimized:app"
    PORT=9000
    export MODEL_PATH="${MODEL_PATH:-iic/SenseVoiceSmall}"
    ;;
  f5)
    SRC_DIR="$REPO/ml-inference/tts_f5"
    VENV="$REPO/.venv-f5-mps"
    REQS="$SRC_DIR/requirements.txt"
    # The container image obtains f5_tts by git-cloning F5-TTS and installing the
    # checkout; natively the published wheel provides the same package.
    EXTRA=(f5-tts)
    MODULE="server:app"
    PORT=9002
    ;;
  *)
    echo "usage: $(basename "$0") <stt-mlx|stt|f5> [--setup-only]" >&2
    exit 2
    ;;
esac

command -v uv >/dev/null || { echo "ERROR: uv not found on PATH" >&2; exit 1; }
[ -f "$REQS" ] || { echo "ERROR: requirements not found: $REQS" >&2; exit 1; }

if [ ! -x "$VENV/bin/python" ]; then
  echo "==> creating venv $VENV"
  uv venv "$VENV" --python 3.11
  echo "==> installing $SERVICE dependencies (macOS/arm64 wheels)"
  uv pip install --python "$VENV/bin/python" -r "$REQS" ${EXTRA[@]+"${EXTRA[@]}"}
fi

# Fail loudly rather than silently serving on CPU: a stack that reports GPU
# acceleration while running on CPU is worse than one that refuses to start,
# because it invites optimising against a number that is not real. MLX and
# PyTorch reach Metal through different APIs, so the probe follows the engine.
if [ "${ACCEL:-torch}" = "mlx" ]; then
  "$VENV/bin/python" - <<'MLXPROBE'
import sys
import mlx.core as mx
dev = str(mx.default_device())
if "gpu" not in dev.lower():
    sys.exit(f"ERROR: MLX default device is {dev}, not the GPU — refusing to start")
print(f"Metal OK — MLX device {dev}")
MLXPROBE
else
  "$VENV/bin/python" - <<'TORCHPROBE'
import sys, torch
if not torch.backends.mps.is_available():
    sys.exit("ERROR: MPS unavailable in this venv — refusing to start (would run on CPU)")
print(f"MPS OK — torch {torch.__version__}")
TORCHPROBE
fi

# Host-side paths, resolved only after the venv exists (the reference clip ships
# inside the f5_tts wheel). server.py's own defaults are absolute container paths
# that cannot be created on macOS, and the repo's life_is_around_us.wav — which
# docker-compose.yml bind-mounts — is not present in the tree.
if [ "$SERVICE" = "f5" ]; then
  export CACHE_DIR="${CACHE_DIR:-$REPO/.cache/f5-tts}"
  mkdir -p "$CACHE_DIR"
  if [ -z "${DEFAULT_REF_AUDIO:-}" ]; then
    DEFAULT_REF_AUDIO="$(find "$VENV/lib" -name 'basic_ref_en.wav' 2>/dev/null | head -1)"
    export DEFAULT_REF_AUDIO
  fi
  [ -f "${DEFAULT_REF_AUDIO:-}" ] || { echo "ERROR: no F5 reference audio found" >&2; exit 1; }
fi

[ "$MODE" = "--setup-only" ] && { echo "setup complete for '$SERVICE'"; exit 0; }

export DEVICE=mps

# torchcodec (pulled in by torchaudio) dlopen()s the FFmpeg shared libraries at
# import time and searches only the interpreter's own lib dir, so a Homebrew
# ffmpeg is invisible to it and audio decoding fails at request time rather than
# at startup. Point the fallback search at Homebrew's prefix explicitly.
BREW_LIB="$( (command -v brew >/dev/null && brew --prefix 2>/dev/null || echo /opt/homebrew) )/lib"
export DYLD_FALLBACK_LIBRARY_PATH="$BREW_LIB${DYLD_FALLBACK_LIBRARY_PATH:+:$DYLD_FALLBACK_LIBRARY_PATH}"
# Some ASR/TTS graphs hit ops Metal does not implement. Without this they raise;
# with it those individual ops run on CPU. Left ON so the service is usable, but
# it is the reason to verify real placement rather than trust this flag.
export PYTORCH_ENABLE_MPS_FALLBACK="${PYTORCH_ENABLE_MPS_FALLBACK:-1}"

echo "==> starting $SERVICE on 0.0.0.0:$PORT with DEVICE=$DEVICE"
cd "$SRC_DIR"
exec "$VENV/bin/python" -m uvicorn "$MODULE" --host 0.0.0.0 --port "$PORT"
