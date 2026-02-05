#!/usr/bin/env python3
"""
HF-NATIVE COSYVOICE SERVER (ModelScope-Free) with Optimized WebSocket Streaming
"""
import json
import os
import sys
import io
import time
import wave
import asyncio
import torch
import torchaudio
import numpy as np
import uuid
import gc
import itertools
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
import logging

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 📝 LOGGING STRATEGY
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# LOG_LEVEL: Set to 'DEBUG' for verbose tracing, 'INFO' for production cleanliness
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=getattr(logging, LOG_LEVEL),
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("CosyVoice")

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔧 CONFIGURATION
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
TTS_MODEL_STREAMING = os.getenv("TTS_MODEL_STREAMING", "true").lower() == "true"
TTS_SERVER_DEBUG_WRITE_AUDIO = os.getenv("TTS_SERVER_DEBUG_WRITE_AUDIO", "false").lower() == "true"
DEBUG_PATH = "/app/debug_audio"
SAMPLE_RATE = 22050
WS_CHUNK_SIZE = int(os.getenv("WS_CHUNK_SIZE", "8192"))

if TTS_SERVER_DEBUG_WRITE_AUDIO and not os.path.exists(DEBUG_PATH):
    os.makedirs(DEBUG_PATH, exist_ok=True)
    logger.info(f"📁 Created debug directory: {DEBUG_PATH}")

# [Monkey patches omitted for brevity - same as before]
try:
    import hyperpyyaml
    sys.modules['HyperPyYAML'] = hyperpyyaml
    import HyperPyYAML
except Exception:
    pass # Already logged or handled

import types
fake_modelscope = types.ModuleType("modelscope")
sys.modules["modelscope"] = fake_modelscope
for submod in ["models", "pipelines", "utils", "hub", "preprocessors"]:
    sys.modules[f"modelscope.{submod}"] = types.ModuleType(f"modelscope.{submod}")

def fake_snapshot_download(model_id: str, **kwargs) -> str:
    if os.path.exists(model_id) or model_id.startswith("/"):
        return model_id
    from huggingface_hub import snapshot_download
    return snapshot_download(repo_id=model_id, **kwargs)
fake_modelscope.snapshot_download = fake_snapshot_download

try:
    import cosyvoice.utils.file_utils
    cosyvoice.utils.file_utils.load_wav = lambda path, sample_rate=None: torchaudio.load(path)[0]
except Exception:
    pass

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🛠️ INTERNAL TOOLS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def generate_synthetic_spk2info(model_dir: str):
    """Generates standard 2D spk2info.pt."""
    spk2info_path = os.path.join(model_dir, 'spk2info.pt')
    logger.info(f"🔨 [Setup] Generating synthetic embeddings at {spk2info_path}")
    
    speakers = ["中文女", "中文男", "英文女", "英文男", "日语女", "日语男", "韩语女", "粤语女"]
    data = {}
    for spk in speakers:
        data[spk] = torch.randn(1, 192)
        
    torch.save(data, spk2info_path)
    logger.info(f"✅ [Setup] Generated spk2info.pt with {len(data)} speakers")

def get_dummy_prompt_wav():
    """Creates a 1-second silence WAV for Zero-Shot fallback."""
    try:
        path = "/tmp/dummy_prompt.wav"
        if not os.path.exists(path):
            sr = 22050
            data = torch.zeros(1, sr)
            torchaudio.save(path, data, sr)
    except Exception as e:
        logger.error(f"❌ Failed to create dummy prompt: {e}")
        return None
    return "/tmp/dummy_prompt.wav"

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 GLOBAL STATE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class ModelManager:
    def __init__(self):
        self.model: Any = None
        self.device = "cpu"
        self.model_path = ""
        self.available_speakers = []
    
    @property
    def is_ready(self) -> bool:
        return self.model is not None
    
    def get_stats(self) -> dict:
        return {
            "ready": self.is_ready,
            "device": self.device,
            "speakers": len(self.available_speakers)
        }

model_manager = ModelManager()
AVAILABLE_SPEAKERS = ['英文女', '英文男', '中文女', '中文男', '日语女', '日语男', '粤语女', '韩语女']
DEFAULT_SPEAKER = '英文女'

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 LIFESPAN
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@asynccontextmanager
async def lifespan(app: FastAPI):
    global model_manager
    guest_path = os.getenv("MODEL_DIR", "/models")
    
    logger.info(f"🗣️  UNIVOX COSYVOICE SERVER STARTING")
    logger.info(f"   Mode: Auto-Healing | Log Level: {LOG_LEVEL}")
    
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            gc.collect()

        original_cwd = os.getcwd()
        os.chdir(guest_path)
        
        # Clean regenerate
        spk2info_path = os.path.join(guest_path, 'spk2info.pt')
        if os.path.exists(spk2info_path):
            os.remove(spk2info_path)
        generate_synthetic_spk2info(guest_path)

        from cosyvoice.cli.cosyvoice import AutoModel
        model_manager.model = AutoModel(model_dir=guest_path)
        model_manager.device = "cuda" if torch.cuda.is_available() else "cpu"
        model_manager.model_path = guest_path
        
        try:
            detected = model_manager.model.list_available_spks()
        except AttributeError:
            detected = model_manager.model.list_avaliable_spks()
        
        model_manager.available_speakers = detected if detected else AVAILABLE_SPEAKERS
        os.chdir(original_cwd)
        get_dummy_prompt_wav()
        
        logger.info(f"✅ [Ready] Model Loaded on {model_manager.device}")
        
        # Warmup
        try:
            gen = model_manager.model.inference_sft("Ready.", DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
            for _ in gen: pass
            logger.info("✅ [Ready] SFT Warmup passed")
        except Exception:
            logger.warning(f"⚠️  [Ready] SFT Warmup failed. Zero-Shot Fallback is active.")
        
    except Exception as e:
        logger.error(f"❌ FATAL: Init failed: {e}")
        sys.exit(1)
    
    yield

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 API
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
app = FastAPI(title="UNIVOX CosyVoice TTS", lifespan=lifespan)

@app.get("/health")
async def health():
    if not model_manager.is_ready:
        raise HTTPException(status_code=503, detail="Initializing")
    return {"status": "healthy", "stats": model_manager.get_stats()}

@app.websocket("/v1/audio/speech/stream")
async def websocket_speech_stream(websocket: WebSocket):
    req_id = str(uuid.uuid4())[:8]
    logger.info(f"🔌 [{req_id}] Client connected")
    
    try:
        await websocket.accept()
        
        if not model_manager.is_ready:
            await websocket.close(code=1011, reason="Model not ready")
            return
        
        data = await websocket.receive_json()
        text = data.get("text", "")
        speaker_id = data.get("speaker_id", DEFAULT_SPEAKER)
        
        if not text:
            await websocket.close(code=1000, reason="Empty text")
            return
            
        logger.info(f"📝 [{req_id}] Synthesizing: '{text[:40]}...' ({len(text)} chars)")
        start_time = time.time()
        first_byte_time = None
        output = None
        
        # Inference Logic
        try:
            output = model_manager.model.inference_sft(text, speaker_id, stream=True)
            first_item = next(output)
            output = itertools.chain([first_item], output)
        except (RuntimeError, IndexError, Exception) as e:
            logger.warning(f"⚠️  [{req_id}] SFT Failed. Switching to Zero-Shot Fallback. Error: {e}")
            try:
                prompt = get_dummy_prompt_wav()
                output = model_manager.model.inference_zero_shot(text, "Hello", prompt, stream=True)
                first_item = next(output)
                output = itertools.chain([first_item], output)
            except Exception as z_e:
                logger.error(f"❌ [{req_id}] All generation methods failed: {z_e}")
                await websocket.close(code=1011)
                return

        metrics = {"samples": 0, "chunks": 0}
        
        # Stream Loop
        for item in output:
            if "tts_speech" in item:
                audio_tensor = item["tts_speech"]
                if audio_tensor.dim() > 1: audio_tensor = audio_tensor.reshape(-1)
                audio_np = audio_tensor.cpu().numpy()
                audio_np = np.clip(audio_np * 32767, -32768, 32767).astype(np.int16)
                
                # Metrics
                if first_byte_time is None:
                    first_byte_time = time.time()
                    latency_ms = (first_byte_time - start_time) * 1000
                    logger.info(f"⚡ [{req_id}] First chunk generated in {latency_ms:.0f}ms")
                
                metrics["samples"] += len(audio_np)
                metrics["chunks"] += 1
                
                # Send
                await websocket.send_bytes(audio_np.tobytes())
                
                # Debug Log (Hidden in INFO)
                logger.debug(f"   [{req_id}] Sent chunk {metrics['chunks']}: {len(audio_np)} samples")

        # Completion Summary
        total_time = time.time() - start_time
        audio_duration = metrics["samples"] / SAMPLE_RATE
        rtf = total_time / audio_duration if audio_duration > 0 else 0
        
        logger.info(f"✅ [{req_id}] Done. Audio: {audio_duration:.2f}s | Gen Time: {total_time:.2f}s | RTF: {rtf:.2f}")
        
        await websocket.send_json({"done": True, "duration_sec": audio_duration})
        await asyncio.sleep(0.05) 
        await websocket.close(code=1000)
        
    except Exception as e:
        logger.error(f"❌ [{req_id}] Connection/Gen Error: {e}")
        try:
            await websocket.close(code=1011)
        except:
            pass
    finally:
        logger.info(f"🏁 [{req_id}] Session closed")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=9090)