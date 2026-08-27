"""Drop-in STT service backed by MLX Whisper, for Apple Silicon.

Why this exists
---------------
The SenseVoice worker targets CUDA and pulls a 936 MB checkpoint from ModelScope,
which measured ~0.29 MB/s from here (~50 minutes). This service speaks the exact
same wire contract as `stt_sensevoice/server_optimized.py`, so the agent, the
compose healthcheck, and STT_SERVER_URL are all unchanged — only the engine
behind the socket differs:

  * MLX runs on the Metal GPU directly (mx.default_device() -> Device(gpu, 0)),
    rather than through PyTorch's MPS shim.
  * Weights come from the HuggingFace CDN, measured ~7 MB/s from here.

The contract, mirrored exactly from the SenseVoice implementation:

  WS  /v1/audio/transcriptions/ws
      recv : one binary frame of raw PCM, int16, mono, 16 kHz
      send : {"text": str, "language": str, "is_final": bool}
  GET /ready   200 once the model is resident, 503 before
  GET /health  status + the accelerator actually in use
"""
import asyncio
import logging
import os
import time

import mlx.core as mx
import mlx_whisper
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(),
                    format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("stt-mlx")

MODEL_REPO = os.getenv("MLX_WHISPER_MODEL", "mlx-community/whisper-large-v3-turbo")
LANGUAGE = os.getenv("STT_LANGUAGE", "auto")
SAMPLE_RATE = int(os.getenv("AUDIO_INPUT_SAMPLE_RATE", "16000"))

# Whisper is trained at 16 kHz; anything else would need resampling before this
# service could be correct, so refuse rather than silently transcribe garbage.
if SAMPLE_RATE != 16000:
    raise SystemExit(f"ERROR: this engine requires 16 kHz input, got {SAMPLE_RATE}")

app = FastAPI(title="UNIVOX STT (MLX Whisper)")
_ready = False


def pcm16_to_float32(raw: bytes) -> np.ndarray:
    """Decode the wire format: raw int16 mono PCM -> float32 in [-1, 1).

    Pure and total: the only input it cannot represent is a truncated sample,
    which is dropped by the even-length trim rather than raising mid-stream.
    """
    if len(raw) % 2:
        raw = raw[:-1]
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(audio: np.ndarray) -> dict:
    """Blocking MLX inference. Called off the event loop via a worker thread."""
    kwargs = {"path_or_hf_repo": MODEL_REPO}
    if LANGUAGE and LANGUAGE != "auto":
        kwargs["language"] = LANGUAGE
    return mlx_whisper.transcribe(audio, **kwargs)


@app.on_event("startup")
async def warm() -> None:
    """Resolve and warm the model before serving.

    Readiness is a real state, not a guess: /ready stays 503 until a genuine
    inference has completed, so nothing downstream can connect to a service that
    would block for a multi-hundred-megabyte download on its first request.
    """
    global _ready
    logger.info("device=%s model=%s", mx.default_device(), MODEL_REPO)
    t0 = time.time()
    silence = np.zeros(SAMPLE_RATE, dtype=np.float32)
    await asyncio.get_running_loop().run_in_executor(None, transcribe, silence)
    _ready = True
    logger.info("model warm in %.1fs — ready", time.time() - t0)


@app.get("/ready")
async def ready():
    if not _ready:
        return JSONResponse({"ready": False}, status_code=503)
    return {"ready": True, "model": MODEL_REPO}


@app.get("/health")
async def health():
    return {
        "status": "healthy" if _ready else "initializing",
        "engine": "mlx-whisper",
        "model": MODEL_REPO,
        # Report the accelerator actually in use rather than probing torch.cuda,
        # which answers "no GPU" on every Apple machine regardless of the truth.
        "device": str(mx.default_device()),
        "gpu": "gpu" in str(mx.default_device()).lower(),
    }


@app.websocket("/v1/audio/transcriptions/ws")
async def websocket_transcribe(websocket: WebSocket):
    await websocket.accept()
    logger.info("websocket client connected")
    if not _ready:
        await websocket.close()
        return

    loop = asyncio.get_running_loop()
    try:
        while True:
            audio = pcm16_to_float32(await websocket.receive_bytes())
            ms = len(audio) / SAMPLE_RATE * 1000
            t0 = time.time()
            result = await loop.run_in_executor(None, transcribe, audio)
            text = (result.get("text") or "").strip()
            took = time.time() - t0
            logger.info("transcribed %.0fms audio in %.2fs (rtf %.2f): %s",
                        ms, took, took / max(ms / 1000, 1e-6), text or "<silence>")
            await websocket.send_json({
                "text": text,
                "language": result.get("language", "unknown"),
                "is_final": True,
            })
    except WebSocketDisconnect:
        logger.info("websocket client disconnected")
