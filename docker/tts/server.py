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
import shutil  # <--- Added for RAM disk copy
import torch
import torchaudio
import numpy as np
import uuid
import gc
import itertools
import re
from abc import ABC, abstractmethod
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, WebSocket
from typing import Optional, List
from loguru import logger
from dotenv import load_dotenv
# Load .env file
load_dotenv()

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔧 CONFIGURATION & SYSTEM INFO
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Core Settings
MODEL_DIR = os.getenv("MODEL_DIR", "/models")
TTS_MODEL_STREAMING = os.getenv("TTS_MODEL_STREAMING", "true").lower() == "true"
TTS_SERVER_DEBUG_WRITE_AUDIO = os.getenv("TTS_SERVER_DEBUG_WRITE_AUDIO", "false").lower() == "true"

# Inference Mode Configuration
TTS_DEFAULT_INFERENCE_MODE = os.getenv("COSYVOICE_INFERENCE_MODE", "zero_shot").lower()

# Codec Configuration
# Supported codecs (comma-separated list, e.g., "opus,pcm")
TTS_SUPPORTED_CODECS = [c.strip().lower() for c in os.getenv("TTS_SUPPORTED_CODECS", "opus,pcm").split(",")]
TTS_DEFAULT_CODEC = os.getenv("TTS_DEFAULT_CODEC", "opus").lower()
# Validate default codec is in supported list
if TTS_DEFAULT_CODEC not in TTS_SUPPORTED_CODECS:
    logger.warning(f"⚠️ TTS_DEFAULT_CODEC '{TTS_DEFAULT_CODEC}' not in supported codecs {TTS_SUPPORTED_CODECS}, falling back to '{TTS_SUPPORTED_CODECS[0]}'")
    TTS_DEFAULT_CODEC = TTS_SUPPORTED_CODECS[0]

# Audio Constants
MODEL_SAMPLE_RATE = 22050
OPUS_SAMPLE_RATE = 24000
WS_CHUNK_SIZE = int(os.getenv("WS_CHUNK_SIZE", "8192"))
VOLUME_GAIN = 1.2
DEBUG_PATH = "/app/debug_audio"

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
# 📦 CODEC SYSTEM (Single Selection)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class AudioCodec(ABC):
    """Base class for audio encoding strategies."""
    @abstractmethod
    def process(self, audio_tensor: torch.Tensor) -> List[bytes]:
        pass
    
    @abstractmethod
    def get_sample_rate(self) -> int:
        pass

class PcmCodec(AudioCodec):
    """Pass-through PCM codec."""
    def get_sample_rate(self) -> int:
        return MODEL_SAMPLE_RATE

    def process(self, audio_tensor: torch.Tensor) -> List[bytes]:
        audio_np = audio_tensor.cpu().numpy() * 32767 * VOLUME_GAIN
        audio_np = np.clip(audio_np, -32768, 32767).astype(np.int16)
        return [audio_np.tobytes()]

class OpusCodec(AudioCodec):
    """Opus codec with 24kHz resampling."""
    def __init__(self):
        try:
            import opuslib
            self.encoder = opuslib.Encoder(OPUS_SAMPLE_RATE, 1, 'voip')
        except ImportError:
            logger.error("❌ 'opuslib' not found. Please pip install opuslib and libopus-dev.")
            raise

        self.resampler = torchaudio.transforms.Resample(orig_freq=MODEL_SAMPLE_RATE, new_freq=OPUS_SAMPLE_RATE)
        self.buffer = torch.tensor([])
        self.frame_size = int(OPUS_SAMPLE_RATE * 0.02) # 20ms

    def get_sample_rate(self) -> int:
        return OPUS_SAMPLE_RATE

    def process(self, audio_tensor: torch.Tensor) -> List[bytes]:
        output_packets = []
        # Resample -> Gain -> Buffer
        resampled = self.resampler(audio_tensor.cpu()) * VOLUME_GAIN
        self.buffer = torch.cat([self.buffer, resampled])
        
        while len(self.buffer) >= self.frame_size:
            frame_tensor = self.buffer[:self.frame_size]
            self.buffer = self.buffer[self.frame_size:]
            
            pcm_data = (frame_tensor.numpy() * 32767).astype(np.int16)
            try:
                encoded_packet = self.encoder.encode(pcm_data.tobytes(), self.frame_size)
                output_packets.append(encoded_packet)
            except Exception as e:
                logger.error(f"❌ Opus Encode Error: {e}")
                
        return output_packets

# Initialize the SINGLE Global Codec Strategy
try:
    if TTS_DEFAULT_CODEC == "opus":
        GLOBAL_CODEC = OpusCodec()
    else:
        GLOBAL_CODEC = PcmCodec()
except Exception as e:
    logger.error(f"❌ Failed to initialize codec '{TTS_DEFAULT_CODEC}': {e}")
    sys.exit(1)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🛠️ INTERNAL TOOLS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class RepetitionFilter:
    """Detects and stops audio loops."""
    def __init__(self, history_size=10):
        self.history: List[np.ndarray] = []
        self.history_size = history_size
        
    def is_repeating(self, new_chunk: np.ndarray) -> bool:
        if len(new_chunk) < 500: return False 
        for old_chunk in self.history:
            if len(new_chunk) != len(old_chunk): continue
            if np.array_equal(new_chunk, old_chunk): return True
        self.history.append(new_chunk)
        if len(self.history) > self.history_size: self.history.pop(0)
        return False

def normalize_text(text: str) -> str:
    if not text: return ""
    replacements = {
        r"\bMt\.": "Mount", r"\bSt\.": "Saint", r"\bDr\.": "Doctor",
        r"\bMr\.": "Mister", r"\bMs\.": "Miss", r"\bMrs\.": "Missus",
        r"\bAve\.": "Avenue", r"\bRd\.": "Road", r"\bBlvd\.": "Boulevard",
        r"\bApt\.": "Apartment", r"\bNo\.": "Number", r"\bvs\.": "versus",
        r"\bft\.": "feet", r"\bin\.": "inches"
    }
    cleaned = text
    for pattern, rep in replacements.items():
        cleaned = re.sub(pattern, rep, cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'(\d+),(?=\d{3})', r'\1', cleaned) 
    cleaned = re.sub(r'(\d)\.(\d)', r'\1 point \2', cleaned)
    return cleaned

def generate_synthetic_spk2info(model_dir: str):
    spk2info_path = os.path.join(model_dir, 'spk2info.pt')
    logger.info(f"🔨 Generating synthetic spk2info.pt at {spk2info_path}")
    speakers = ["中文女", "中文男", "英文女", "英文男", "日语女", "日语男", "韩语女", "粤语女"]
    data = {}
    for spk in speakers:
        data[spk] = torch.randn(1, 1, 192)
    torch.save(data, spk2info_path)
    logger.info(f"✅ Generated 3D spk2info.pt")

def get_dummy_prompt_wav():
    """Generates prompt and caches it to RAM Disk for speed."""
    try:
        # 1. Create source file if missing
        source_path = "/tmp/dummy_prompt.wav"
        if not os.path.exists(source_path):
            sr = 16000 # CosyVoice expects 16k
            data = torch.zeros(1, int(sr * 0.5)) 
            torchaudio.save(source_path, data, sr)
            
        # 2. 🟢 TRICK: Copy to /dev/shm (RAM Disk) to eliminate Disk I/O
        # This gives us a valid file path string (which the library demands)
        # but 0ms latency reading (because it's actually in RAM).
        ram_path = "/dev/shm/univox_prompt.wav"
        if not os.path.exists(ram_path):
            shutil.copy(source_path, ram_path)
            logger.info(f"🚀 Cached prompt to RAM Disk: {ram_path}")
            
        return ram_path
        
    except Exception as e:
        logger.error(f"❌ Failed to create dummy prompt: {e}")
        return None

async def _save_server_debug_audio(all_chunks: list, req_id: str):
    """Saves generated audio to disk. Only works for PCM currently."""
    if not TTS_SERVER_DEBUG_WRITE_AUDIO or not all_chunks: return
    try:
        if isinstance(GLOBAL_CODEC, OpusCodec):
            logger.debug("ℹ️  [Debug] Skipping WAV save for OPUS stream")
            return

        full_audio = b''.join(all_chunks)
        filename = f"{DEBUG_PATH}/server_{req_id}_{int(time.time())}.wav"
        with wave.open(filename, 'wb') as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(MODEL_SAMPLE_RATE)
            wf.writeframes(full_audio)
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
        self.prompt_path = None # 🟢 NEW: Cache for path

model_manager = ModelManager()
DEFAULT_SPEAKER = '英文女'

@asynccontextmanager
async def lifespan(app: FastAPI):
    global model_manager
    
    # 📝 UPDATED STARTUP LOGS WITH ICONS
    print("="*60)
    print(f"🗣️  UNIVOX COSYVOICE SERVER STARTING")
    print(f"📂 Model Path:    {MODEL_DIR}")
    print(f"🎧 Supported Codecs: {', '.join(c.upper() for c in TTS_SUPPORTED_CODECS)}")
    print(f"🎧 Default Codec: {TTS_DEFAULT_CODEC.upper()}")
    print(f"🌊 Streaming:     {TTS_MODEL_STREAMING}")
    print(f"🔊 Volume Gain:   {int(VOLUME_GAIN * 100)}%")
    print(f"🎼 Output Rate:   {GLOBAL_CODEC.get_sample_rate()} Hz")
    if torch.cuda.is_available():
        print(f"🎮 GPU:    {torch.cuda.get_device_name(0)}")
        print(f"💾 VRAM:   {torch.cuda.get_device_properties(0).total_memory / 1e9:.2f} GB")
    else:
        print(f"   ⚙️  Device:        CPU (Warning: Slow)")
    print("="*60)
    
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            gc.collect()

        os.chdir(MODEL_DIR)
        
        spk2info_path = os.path.join(MODEL_DIR, 'spk2info.pt')
        if os.path.exists(spk2info_path):
            os.remove(spk2info_path)
        generate_synthetic_spk2info(MODEL_DIR)

        from cosyvoice.cli.cosyvoice import AutoModel
        model_manager.model = AutoModel(model_dir=MODEL_DIR)
        model_manager.device = "cuda" if torch.cuda.is_available() else "cpu"
        
        # 🟢 FIX: Initialize RAM Disk Cache
        model_manager.prompt_path = get_dummy_prompt_wav()
        
        logger.info(f"✅ [Ready] Model Loaded on {model_manager.device}")
        
        # Warmup
        try:
            gen = model_manager.model.inference_sft("Ready.", DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
            for _ in gen: pass
            logger.info("✅ SFT Warmup complete")
        except Exception as e:
            logger.warning(f"⚠️  SFT Warmup failed ({e}). Testing Zero-Shot...")
            try:
                # Use cached RAM path
                p_path = model_manager.prompt_path if model_manager.prompt_path else "/tmp/dummy_prompt.wav"
                gen = model_manager.model.inference_zero_shot("Ready.", "Speaker.", p_path, stream=TTS_MODEL_STREAMING)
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
    return {
        "status": "healthy",
        "default_codec": TTS_DEFAULT_CODEC,
        "default_mode": TTS_DEFAULT_INFERENCE_MODE,
        "device": model_manager.device
    }

@app.websocket("/v1/audio/speech/stream")
async def websocket_speech_stream(websocket: WebSocket):
    req_id = str(uuid.uuid4())[:8]
    logger.info(f"🔌 [{req_id}] Client connected")
    
    try:
        await websocket.accept()
        
        data = await websocket.receive_json()
        raw_text = data.get("text", "")
        
        # 🟢 1. GET MODE FROM REQUEST OR ENV
        requested_mode = data.get("mode", TTS_DEFAULT_INFERENCE_MODE).lower()
        
        requested_codec = data.get("codec", TTS_DEFAULT_CODEC).lower()
        
        # Validate codec against supported list
        if requested_codec not in TTS_SUPPORTED_CODECS:
            logger.warning(f"⚠️ [{req_id}] Unsupported codec '{requested_codec}', falling back to {TTS_DEFAULT_CODEC}")
            requested_codec = TTS_DEFAULT_CODEC
        
        # Create fresh codec instance for each request to avoid buffer state issues
        if requested_codec == "opus":
            codec = OpusCodec()
        else:
            codec = PcmCodec()
        
        logger.info(f"🎧 [{req_id}] Using codec: {requested_codec.upper()} | Mode: {requested_mode.upper()}")
        
        if not raw_text:
            await websocket.close(code=1000)
            return
            
        text = normalize_text(raw_text)
        logger.info(f"📝 [{req_id}] Input: '{raw_text[:200]}...'")
        logger.info(f"🔍 [{req_id}] Norm:  '{text[:200]}...'")
        
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            
        start_time = time.time()
        first_byte_time = None
        output = None
        
        # 🟢 2. OPTIMIZED INFERENCE LOGIC (Using RAM Cache)
        try:
            if requested_mode == "zero_shot":
                # FAST PATH: Skip SFT completely, use RAM disk prompt
                prompt_path = model_manager.prompt_path if model_manager.prompt_path else "/tmp/dummy_prompt.wav"
                output = model_manager.model.inference_zero_shot(text, "Speaker.", prompt_path, stream=True)
            else:
                # DEFAULT PATH: Try SFT (keep fallback for backward compatibility)
                try:
                    output = model_manager.model.inference_sft(text, DEFAULT_SPEAKER, stream=True)
                except Exception as e:
                    logger.warning(f"⚠️  [{req_id}] SFT Failed ({e}). Switching to Zero-Shot Fallback.")
                    prompt_path = model_manager.prompt_path if model_manager.prompt_path else "/tmp/dummy_prompt.wav"
                    output = model_manager.model.inference_zero_shot(text, "Speaker.", prompt_path, stream=True)

            first_item = next(output)
            output = itertools.chain([first_item], output)
        except Exception as e:
            logger.error(f"❌ [{req_id}] Generation failed: {e}")
            await websocket.close(code=1011)
            return

        metrics = {"samples": 0, "chunks": 0, "bytes_sent": 0}
        all_chunks_debug = [] if TTS_SERVER_DEBUG_WRITE_AUDIO else None
        
        has_speech_started = False
        SILENCE_THRESHOLD = 100 
        rep_filter = RepetitionFilter(history_size=8)
        
        for item in output:
            # 🟢 FIX: Check for client disconnection/orphan state
            if websocket.client_state.name == "DISCONNECTED":
                logger.warning(f"🛑 [{req_id}] Client disconnected - stopping generation")
                break

            if "tts_speech" in item:
                audio_tensor = item["tts_speech"]
                if audio_tensor.dim() > 1: audio_tensor = audio_tensor.reshape(-1)
                
                # Analyze Raw Samples (Before Encoding)
                raw_np = (audio_tensor.cpu().numpy() * 32767).astype(np.int16)
                
                # Filter 1: Silence
                if not has_speech_started:
                    peak = np.max(np.abs(raw_np))
                    if peak < SILENCE_THRESHOLD: continue 
                    else: has_speech_started = True
                
                # Filter 2: Loop Detection
                if rep_filter.is_repeating(raw_np):
                    logger.warning(f"⚠️ [{req_id}] Loop detected. Stopping stream.")
                    break 

                # Process using selected Codec (Opus/PCM)
                encoded_packets = codec.process(audio_tensor)
                
                metrics["samples"] += len(raw_np)
                
                if first_byte_time is None and len(encoded_packets) > 0:
                    first_byte_time = time.time()
                    latency_ms = (first_byte_time - start_time) * 1000
                    logger.info(f"⚡ [{req_id}] First chunk: {latency_ms:.0f}ms")

                # 🟢 FIX: Wrap send in try/except to catch dropped connections
                try:
                    for packet in encoded_packets:
                        metrics["chunks"] += 1
                        metrics["bytes_sent"] += len(packet)
                        if all_chunks_debug != None: all_chunks_debug.append(packet)
                        await websocket.send_bytes(packet)
                except Exception as e:
                    logger.warning(f"🛑 [{req_id}] Send failed (client likely gone): {e}")
                    break

        total_time = time.time() - start_time
        audio_duration = metrics["samples"] / MODEL_SAMPLE_RATE
        rtf = total_time / audio_duration if audio_duration > 0 else 0
        
        logger.info(f"✅ [{req_id}] Done. Audio: {audio_duration:.2f}s | Gen Time: {total_time:.2f}s | RTF: {rtf:.2f}")
        
        if all_chunks_debug:
            await _save_server_debug_audio(all_chunks_debug, req_id)
        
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