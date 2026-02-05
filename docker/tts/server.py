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
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional, Literal, Any
import logging

# Configure logging
logger = logging.getLogger(__name__)
logger.setLevel(getattr(logging, os.getenv("LOG_LEVEL", "INFO")))

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔧 CONFIGURATION
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
TTS_MODEL_STREAMING = os.getenv("TTS_MODEL_STREAMING", "true").lower() == "true"
TTS_SERVER_DEBUG_WRITE_AUDIO = os.getenv("TTS_SERVER_DEBUG_WRITE_AUDIO", "true").lower() == "true"
DEBUG_PATH = "/app/debug_audio"
SAMPLE_RATE = 22050
WS_CHUNK_SIZE = int(os.getenv("WS_CHUNK_SIZE", "8192"))

if TTS_SERVER_DEBUG_WRITE_AUDIO and not os.path.exists(DEBUG_PATH):
    os.makedirs(DEBUG_PATH, exist_ok=True)
    logger.info(f"📁 Created debug directory: {DEBUG_PATH}")

# HyperPyYAML patch
try:
    import hyperpyyaml
    sys.modules['HyperPyYAML'] = hyperpyyaml
    import HyperPyYAML
    logger.info("✅ HyperPyYAML import fixed via sys.modules patch")
except Exception as e:
    logger.error(f"❌ CRITICAL: hyperpyyaml patch failed! ({e})")
    sys.exit(1)

# ModelScope immunization
import types
fake_modelscope = types.ModuleType("modelscope")
sys.modules["modelscope"] = fake_modelscope
for submod in ["models", "pipelines", "utils", "hub", "preprocessors"]:
    fake_sub = types.ModuleType(f"modelscope.{submod}")
    sys.modules[f"modelscope.{submod}"] = fake_sub
    setattr(fake_modelscope, submod, fake_sub)

def fake_snapshot_download(model_id: str, **kwargs) -> str:
    if os.path.exists(model_id) or model_id.startswith("/"):
        return model_id
    from huggingface_hub import snapshot_download
    return snapshot_download(repo_id=model_id, **kwargs)

fake_modelscope.snapshot_download = fake_snapshot_download
logger.info("✅ ModelScope immunized: Fake snapshot_download active")

try:
    import cosyvoice.utils.file_utils
    cosyvoice.utils.file_utils.load_wav = lambda path, sample_rate=None: torchaudio.load(path)[0]
    logger.info("✅ Audio loader patched: torchaudio backend active")
except Exception as e:
    logger.warning(f"⚠️  Audio patch skipped: {e}")

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🛠️ INTERNAL TOOLS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def generate_synthetic_spk2info(model_dir: str):
    """Generates standard 2D spk2info.pt."""
    spk2info_path = os.path.join(model_dir, 'spk2info.pt')
    logger.info(f"🔨 Generating synthetic spk2info.pt at {spk2info_path}")
    
    speakers = ["中文女", "中文男", "英文女", "英文男", "日语女", "日语男", "韩语女", "粤语女"]
    data = {}
    for spk in speakers:
        data[spk] = torch.randn(1, 192)
        
    torch.save(data, spk2info_path)
    logger.info(f"✅ Generated spk2info.pt")

def get_dummy_prompt_wav():
    """Creates a 1-second silence WAV for Zero-Shot fallback."""
    try:
        path = "/tmp/dummy_prompt.wav"
        if not os.path.exists(path):
            sr = 22050
            data = torch.zeros(1, sr)
            torchaudio.save(path, data, sr)
            logger.info("✅ Generated dummy prompt for Zero-Shot fallback")
        return path
    except Exception as e:
        logger.error(f"❌ Failed to create dummy prompt: {e}")
        return None

async def _save_debug_audio(all_audio_chunks: list, connection_id: str, sample_rate: int):
    """Save debug audio file."""
    try:
        if not all_audio_chunks: return
        full_audio = np.concatenate(all_audio_chunks)
        timestamp = int(time.time())
        debug_filename = f"{DEBUG_PATH}/server_{connection_id}_{timestamp}.wav"
        
        # Save as WAV
        with wave.open(debug_filename, 'wb') as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(full_audio.tobytes())
        
        logger.info(f"💾 Debug Audio Saved: {debug_filename}")
    except Exception as e:
        logger.error(f"❌ Failed to save debug audio: {e}")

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
            "available_speakers": self.available_speakers,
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
    
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            gc.collect()

        original_cwd = os.getcwd()
        os.chdir(guest_path)
        
        spk2info_path = os.path.join(guest_path, 'spk2info.pt')
        if not os.path.exists(spk2info_path):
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
        
        logger.info(f"✅ Model Loaded. Speakers: {len(model_manager.available_speakers)}")
        
        # Warmup
        logger.info("🔄 Running warmup sequence...")
        try:
            gen = model_manager.model.inference_sft("Ready.", DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
            for _ in gen: pass
            logger.info("✅ SFT Warmup successful.")
        except Exception as e:
            logger.warning(f"⚠️  SFT Warmup failed. Testing Zero-Shot Fallback...")
            try:
                prompt_wav = get_dummy_prompt_wav()
                gen = model_manager.model.inference_zero_shot("Ready.", "Prompt.", prompt_wav, stream=TTS_MODEL_STREAMING)
                for _ in gen: pass
                logger.info("✅ Zero-Shot Warmup successful.")
            except Exception as z_e:
                logger.error(f"❌ All warmups failed: {z_e}")
        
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
        raise HTTPException(status_code=503, detail="Model initializing")
    return {"status": "healthy", "stats": model_manager.get_stats()}

@app.websocket("/v1/audio/speech/stream")
async def websocket_speech_stream(websocket: WebSocket):
    connection_id = str(uuid.uuid4())[:8]
    logger.info(f"🔌 WebSocket streaming started: {connection_id}")
    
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
            
        logger.info(f"📝 TTS Request [{connection_id}]: {text[:50]}...")
        start_time = time.time()
        output = None
        
        # 🛡️ ROBUST INFERENCE
        try:
            output = model_manager.model.inference_sft(text, speaker_id, stream=True)
            first_item = next(output)
            output = itertools.chain([first_item], output)
            
        except (RuntimeError, IndexError, Exception) as e:
            logger.warning(f"⚠️  SFT Failed: {e}. Switching to Zero-Shot Fallback...")
            try:
                prompt_wav = get_dummy_prompt_wav()
                output = model_manager.model.inference_zero_shot(text, "Hello.", prompt_wav, stream=True)
                first_item = next(output)
                output = itertools.chain([first_item], output)
                logger.info("✅ Zero-Shot Fallback active.")
            except Exception as z_e:
                logger.error(f"❌ Fallback Failed: {z_e}")
                await websocket.send_json({"error": "TTS Generation Failed"})
                await websocket.close(code=1011)
                return

        metrics = {"chunks": 0, "samples": 0}
        all_audio_chunks = []
        
        logger.info(f"🎵 Starting audio generation: {connection_id}")
        
        for item in output:
            if "tts_speech" in item:
                audio_tensor = item["tts_speech"]
                if audio_tensor.dim() > 1: audio_tensor = audio_tensor.reshape(-1)
                audio_np = audio_tensor.cpu().numpy()
                audio_np = np.clip(audio_np * 32767, -32768, 32767).astype(np.int16)
                
                metrics["chunks"] += 1
                metrics["samples"] += len(audio_np)
                
                if TTS_SERVER_DEBUG_WRITE_AUDIO:
                    all_audio_chunks.append(audio_np.copy())
                
                audio_bytes = audio_np.tobytes()
                for i in range(0, len(audio_bytes), WS_CHUNK_SIZE):
                    await websocket.send_bytes(audio_bytes[i:i + WS_CHUNK_SIZE])
                    
        total_time = time.time() - start_time
        logger.info(f"✅ Generated: {metrics['chunks']} chunks, {metrics['samples']} samples in {total_time:.2f}s")
        
        # Save Debug Audio
        if TTS_SERVER_DEBUG_WRITE_AUDIO:
            await _save_debug_audio(all_audio_chunks, connection_id, SAMPLE_RATE)
        
        await websocket.send_json({"done": True, "duration_sec": metrics["samples"]/SAMPLE_RATE})
        await asyncio.sleep(0.05) 
        await websocket.close(code=1000)
        
    except Exception as e:
        logger.error(f"❌ Connection error: {e}")
        try:
            await websocket.send_json({"error": str(e)})
            await websocket.close(code=1011)
        except:
            pass
    finally:
        logger.info(f"🏁 WebSocket session terminated: {connection_id}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=9090)