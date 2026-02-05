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
import re
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, WebSocket
from typing import Optional, List
import logging

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 📝 LOGGING
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    format="%(asctime)s.%(msecs)03d [%(levelname)s] %(message)s",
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

# [Monkey Patches]
try:
    import hyperpyyaml
    sys.modules['HyperPyYAML'] = hyperpyyaml
    import HyperPyYAML
except Exception: pass

import types
fake_modelscope = types.ModuleType("modelscope")
sys.modules["modelscope"] = fake_modelscope
for submod in ["models", "pipelines", "utils", "hub", "preprocessors"]:
    sys.modules[f"modelscope.{submod}"] = types.ModuleType(f"modelscope.{submod}")

def fake_snapshot_download(model_id: str, **kwargs) -> str:
    if os.path.exists(model_id) or model_id.startswith("/"): return model_id
    from huggingface_hub import snapshot_download
    return snapshot_download(repo_id=model_id, **kwargs)
fake_modelscope.snapshot_download = fake_snapshot_download

try:
    import cosyvoice.utils.file_utils
    cosyvoice.utils.file_utils.load_wav = lambda path, sample_rate=None: torchaudio.load(path)[0]
except Exception: pass

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🛠️ INTERNAL TOOLS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class RepetitionFilter:
    """
    Safety Rail: Detects if the model is generating the exact same audio repeatedly.
    """
    def __init__(self, history_size=10):
        self.history: List[np.ndarray] = []
        self.history_size = history_size
        
    def is_repeating(self, new_chunk: np.ndarray) -> bool:
        # Compare new_chunk against the last N chunks
        for old_chunk in self.history:
            if len(new_chunk) != len(old_chunk): continue
            
            # Efficient check: if arrays are identical, we are looping
            if np.array_equal(new_chunk, old_chunk):
                return True
                
        self.history.append(new_chunk)
        if len(self.history) > self.history_size:
            self.history.pop(0)
        return False

def normalize_text(text: str) -> str:
    """Cleans text for better pronunciation."""
    if not text: return ""
    
    # 1. Expand Abbreviations
    replacements = {
        r"\bMt\.": "Mount",
        r"\bSt\.": "Saint",
        r"\bDr\.": "Doctor",
        r"\bMr\.": "Mister",
        r"\bMs\.": "Miss",
        r"\bMrs\.": "Missus",
        r"\bAve\.": "Avenue",
        r"\bRd\.": "Road",
        r"\bBlvd\.": "Boulevard",
        r"\bApt\.": "Apartment",
        r"\bNo\.": "Number",
        r"\bvs\.": "versus",
        r"\bft\.": "feet",
        r"\bin\.": "inches"
    }
    
    cleaned = text
    for pattern, replacement in replacements.items():
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)
    
    # 2. Fix Numbers (20,310 -> 20310) to remove pause
    cleaned = re.sub(r'(\d+),(?=\d{3})', r'\1', cleaned)

    # 3. Fix Decimals (1.38 -> 1 point 38)
    cleaned = re.sub(r'(\d)\.(\d)', r'\1 point \2', cleaned)
    
    return cleaned

def generate_synthetic_spk2info(model_dir: str):
    """Generates 3D spk2info.pt [1, 1, 192] for 0.5B compatibility."""
    spk2info_path = os.path.join(model_dir, 'spk2info.pt')
    logger.info(f"🔨 Generating synthetic spk2info.pt at {spk2info_path}")
    speakers = ["中文女", "中文男", "英文女", "英文男", "日语女", "日语男", "韩语女", "粤语女"]
    data = {}
    for spk in speakers:
        data[spk] = torch.randn(1, 1, 192) # 3D Tensor
    torch.save(data, spk2info_path)
    logger.info(f"✅ Generated 3D spk2info.pt")

def get_dummy_prompt_wav():
    """Creates a 0.5s SILENCE WAV for Zero-Shot fallback."""
    try:
        path = "/tmp/dummy_prompt.wav"
        if not os.path.exists(path):
            sr = 22050
            data = torch.zeros(1, int(sr * 0.5)) 
            torchaudio.save(path, data, sr)
    except Exception as e:
        logger.error(f"❌ Failed to create dummy prompt: {e}")
        return None
    return "/tmp/dummy_prompt.wav"

async def _save_server_debug_audio(all_chunks: list, req_id: str):
    if not TTS_SERVER_DEBUG_WRITE_AUDIO or not all_chunks: return
    try:
        full_audio = np.concatenate(all_chunks)
        filename = f"{DEBUG_PATH}/server_{req_id}_{int(time.time())}.wav"
        with wave.open(filename, 'wb') as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(full_audio.tobytes())
        logger.info(f"💾 [Debug] Saved audio to {filename}")
    except Exception as e:
        logger.error(f"❌ Failed to save debug audio: {e}")

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 GLOBAL STATE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class ModelManager:
    def __init__(self):
        self.model: Any = None
        self.device = "cpu"

model_manager = ModelManager()
DEFAULT_SPEAKER = '英文女'

@asynccontextmanager
async def lifespan(app: FastAPI):
    global model_manager
    guest_path = os.getenv("MODEL_DIR", "/models")
    
    logger.info(f"🗣️  UNIVOX COSYVOICE SERVER STARTING")
    
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            gc.collect()

        os.chdir(guest_path)
        
        # Always regenerate to ensure correct 3D shape
        spk2info_path = os.path.join(guest_path, 'spk2info.pt')
        if os.path.exists(spk2info_path):
            os.remove(spk2info_path)
        generate_synthetic_spk2info(guest_path)

        from cosyvoice.cli.cosyvoice import AutoModel
        model_manager.model = AutoModel(model_dir=guest_path)
        model_manager.device = "cuda" if torch.cuda.is_available() else "cpu"
        
        get_dummy_prompt_wav()
        logger.info(f"✅ [Ready] Model Loaded on {model_manager.device}")
        
        # Warmup
        try:
            # Try SFT first
            gen = model_manager.model.inference_sft("Ready.", DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
            for _ in gen: pass
            logger.info("✅ SFT Warmup complete")
        except Exception as e:
            logger.warning(f"⚠️  SFT Warmup failed ({e}). Testing Zero-Shot...")
            try:
                prompt = get_dummy_prompt_wav()
                gen = model_manager.model.inference_zero_shot("Ready.", "Speaker.", prompt, stream=TTS_MODEL_STREAMING)
                for _ in gen: pass
                logger.info("✅ Zero-Shot Warmup complete")
            except Exception as z:
                logger.error(f"❌ All warmups failed: {z}")
        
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
    if not model_manager.model: raise HTTPException(status_code=503)
    return {"status": "healthy"}

@app.websocket("/v1/audio/speech/stream")
async def websocket_speech_stream(websocket: WebSocket):
    req_id = str(uuid.uuid4())[:8]
    logger.info(f"🔌 [{req_id}] Client connected")
    
    try:
        await websocket.accept()
        
        data = await websocket.receive_json()
        raw_text = data.get("text", "")
        
        if not raw_text:
            await websocket.close(code=1000)
            return
            
        # NORMALIZE
        text = normalize_text(raw_text)
        logger.info(f"📝 [{req_id}] Input: '{raw_text[:200]}...'")
        logger.info(f"🔍 [{req_id}] Norm:  '{text[:200]}...'")
        
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            
        start_time = time.time()
        first_byte_time = None
        output = None
        
        # 🛡️ ROBUST INFERENCE
        try:
            # 1. Try SFT (Stable, Preferred)
            output = model_manager.model.inference_sft(text, DEFAULT_SPEAKER, stream=True)
            first_item = next(output)
            output = itertools.chain([first_item], output)
            
        except Exception as e:
            logger.warning(f"⚠️  [{req_id}] SFT Failed ({e}). Switching to Zero-Shot Fallback.")
            try:
                # 2. Fallback to Zero-Shot (If SFT crashes)
                prompt = get_dummy_prompt_wav()
                output = model_manager.model.inference_zero_shot(text, "Speaker.", prompt, stream=True)
                first_item = next(output)
                output = itertools.chain([first_item], output)
            except Exception as z_e:
                logger.error(f"❌ [{req_id}] Generation failed: {z_e}")
                await websocket.close(code=1011)
                return

        metrics = {"samples": 0, "chunks": 0}
        all_audio_chunks = [] if TTS_SERVER_DEBUG_WRITE_AUDIO else None
        
        # FILTERS
        has_speech_started = False
        SILENCE_THRESHOLD = 100 
        rep_filter = RepetitionFilter(history_size=8) # Track last 8 chunks
        
        for item in output:
            if "tts_speech" in item:
                audio_tensor = item["tts_speech"]
                if audio_tensor.dim() > 1: audio_tensor = audio_tensor.reshape(-1)
                
                audio_np = audio_tensor.cpu().numpy()
                audio_np = np.clip(audio_np * 32767, -32768, 32767).astype(np.int16)
                
                # Filter 1: Trim Leading Silence
                if not has_speech_started:
                    peak = np.max(np.abs(audio_np))
                    if peak < SILENCE_THRESHOLD:
                        continue 
                    else:
                        has_speech_started = True
                
                # Filter 2: Loop Detection (Safety Rail)
                if rep_filter.is_repeating(audio_np):
                    logger.warning(f"⚠️ [{req_id}] Loop detected. Stopping stream.")
                    break 

                metrics["samples"] += len(audio_np)
                metrics["chunks"] += 1
                
                if first_byte_time is None:
                    first_byte_time = time.time()
                    latency_ms = (first_byte_time - start_time) * 1000
                    logger.info(f"⚡ [{req_id}] First chunk: {latency_ms:.0f}ms")

                if all_audio_chunks is not None:
                    all_audio_chunks.append(audio_np.copy())
                
                await websocket.send_bytes(audio_np.tobytes())

        total_time = time.time() - start_time
        audio_duration = metrics["samples"] / SAMPLE_RATE
        rtf = total_time / audio_duration if audio_duration > 0 else 0
        
        logger.info(f"✅ [{req_id}] Done. Audio: {audio_duration:.2f}s | Gen Time: {total_time:.2f}s | RTF: {rtf:.2f}")
        
        if all_audio_chunks:
            await _save_server_debug_audio(all_audio_chunks, req_id)
        
        await websocket.send_json({"done": True, "duration_sec": audio_duration})
        await asyncio.sleep(0.05) 
        await websocket.close(code=1000)
        
    except Exception as e:
        logger.error(f"❌ [{req_id}] Error: {e}")
        try: await websocket.close(code=1011)
        except: pass
    finally:
        logger.info(f"🏁 [{req_id}] Session closed")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=9090)