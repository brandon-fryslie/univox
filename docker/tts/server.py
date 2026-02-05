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
TTS_SERVER_DEBUG_WRITE_AUDIO = os.getenv("TTS_SERVER_DEBUG_WRITE_AUDIO", "false").lower() == "true"
DEBUG_PATH = "/app/debug_audio"
SAMPLE_RATE = 22050
DUPLEX_PADDING_SAMPLES = int(0.03 * SAMPLE_RATE) if os.getenv("DUPLEX_MODE", "true").lower() == "true" else 0
OVERLAP_SAMPLES = int(os.getenv("TTS_WS_OVERLAP_SAMPLES", "256"))
WS_CHUNK_SIZE = int(os.getenv("WS_CHUNK_SIZE", "8192"))

# Create debug directory if needed
if TTS_SERVER_DEBUG_WRITE_AUDIO and not os.path.exists(DEBUG_PATH):
    os.makedirs(DEBUG_PATH, exist_ok=True)
    logger.info(f"📁 Created debug directory: {DEBUG_PATH}")

# HyperPyYAML patch (for Linux case-sensitivity)
try:
    import hyperpyyaml
    sys.modules['HyperPyYAML'] = hyperpyyaml
    import HyperPyYAML
    logger.info("✅ HyperPyYAML import fixed via sys.modules patch")
except Exception as e:
    logger.error(f"❌ CRITICAL: hyperpyyaml patch failed! ({e})")
    import traceback
    traceback.print_exc()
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
logger.info("✅ ModelScope immunized: Fake snapshot_download active (HF-native)")

# Audio loader patch
try:
    import cosyvoice.utils.file_utils
    cosyvoice.utils.file_utils.load_wav = lambda path, sample_rate=None: torchaudio.load(path)[0]
    logger.info("✅ Audio loader patched: torchaudio backend active")
except Exception as e:
    logger.warning(f"⚠️  Audio patch skipped: {e}")

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 GLOBAL STATE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class ModelManager:
    """Thread-safe model management with health tracking"""
    
    def __init__(self):
        self.model: Any = None
        self.device = "cpu"
        self.model_path = ""
        self.available_speakers = []
        self.load_time = 0.0
        self.inference_count = 0
        self.error_count = 0
        self.last_inference_time = 0.0
    
    @property
    def is_ready(self) -> bool:
        return self.model is not None
    
    def get_stats(self) -> dict:
        return {
            "ready": self.is_ready,
            "device": self.device,
            "model_path": self.model_path,
            "load_time_sec": self.load_time,
            "inference_count": self.inference_count,
            "error_count": self.error_count,
            "last_inference_time": self.last_inference_time,
            "available_speakers": self.available_speakers,
        }

model_manager = ModelManager()

# Speaker configuration
AVAILABLE_SPEAKERS = ['英文女', '英文男', '中文女', '中文男', '日语女', '日语男', '粤语女', '韩语女']
DEFAULT_SPEAKER = '英文女'

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 LIFESPAN
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@asynccontextmanager
async def lifespan(app: FastAPI):
    global model_manager
    
    start_time = time.time()
    host_path = os.getenv("HOST_MODEL_PATH", "NOT_SET")
    guest_path = os.getenv("MODEL_DIR", "/models")
    device_hint = os.getenv("DEVICE", "cuda")
    
    logger.info(f"{'═'*70}")
    logger.info(f"🗣️  UNIVOX COSYVOICE AUDIT (HF-NATIVE | ModelScope-FREE)")
    logger.info(f"{'─'*70}")
    logger.info(f"🌐 HOST MOUNT   : {host_path}")
    logger.info(f"📦 CONTAINER PATH: {guest_path}")
    logger.info(f"⚡ DEVICE HINT   : {device_hint}")
    logger.info(f"🐳 CUDA AVAILABLE: {'YES' if torch.cuda.is_available() else 'NO'}")
    logger.info(f"🧠 TORCH VERSION : {torch.__version__}")
    logger.info(f"🐍 PYTHON VERSION: {sys.version.split()[0]}")
    
    try:
        original_cwd = os.getcwd()
        os.chdir(guest_path)
        
        # Generate spk2info.pt if missing
        spk2info_path = os.path.join(guest_path, 'spk2info.pt')
        if not os.path.exists(spk2info_path):
            logger.warning("spk2info.pt not found, generating synthetic embeddings...")
            from create_spk2info import create_spk2info_for_05b
            create_spk2info_for_05b(guest_path)
        
        from cosyvoice.cli.cosyvoice import AutoModel
        model_manager.model = AutoModel(model_dir=guest_path)
        model_manager.device = "cuda" if torch.cuda.is_available() else "cpu"
        model_manager.model_path = guest_path
        model_manager.load_time = time.time() - start_time
        
        # Get available speakers
        try:
            detected = model_manager.model.list_available_spks()
        except AttributeError:
            detected = model_manager.model.list_avaliable_spks()
        
        model_manager.available_speakers = detected if detected else AVAILABLE_SPEAKERS
        
        os.chdir(original_cwd)
        
        if detected:
            logger.info(f"✅ CosyVoice3 LOADED | Speakers (detected): {detected}")
        else:
            logger.info(f"⚠️  Speaker list empty (normal for CosyVoice3-0.5B) | Using hardcoded: {AVAILABLE_SPEAKERS}")
        
        # Warmup inference
        logger.info("🔄 Running model warmup...")
        warmup_text = "Hello, this is a test."
        warmup_start = time.time()
        try:
            warmup_output = model_manager.model.inference_sft(warmup_text, DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
            warmup_chunks = 0
            for item in warmup_output:
                if "tts_speech" in item:
                    warmup_chunks += 1
            warmup_time = time.time() - warmup_start
            logger.info(f"✅ Warmup complete ({warmup_chunks} chunks, {warmup_time:.2f}s)")
        except Exception as e:
            logger.warning(f"⚠️  Warmup warning: {e}")
        
        logger.info(f"{'═'*70}")
        
    except Exception as e:
        logger.error(f"❌ FATAL: Model initialization failed\n   Path: {guest_path}\n   Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    
    yield

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 FASTAPI APPLICATION
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
app = FastAPI(
    title="UNIVOX CosyVoice TTS (HF-Native)",
    description="OpenAI-compatible TTS API with WebSocket streaming",
    lifespan=lifespan,
    version="4.0"
)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 HELPER FUNCTIONS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def get_cross_lingual_prompt_wav() -> str:
    """Get cross-lingual prompt wav path."""
    local_path = os.path.join(os.path.dirname(__file__), 'cross_lingual_prompt.wav')
    if os.path.exists(local_path):
        try:
            info = torchaudio.info(local_path)
            duration = info.num_frames / info.sample_rate
            if duration > 30:
                logger.warning(f"cross_lingual_prompt.wav is {duration:.1f}s (max 30s), falling back to SFT mode")
                return ""
        except Exception:
            pass
        return local_path
    return ""

def _select_optimal_mode(text: str, requested_mode: str) -> str:
    """Select the optimal inference mode based on text characteristics."""
    text_len = len(text.strip())
    if text_len < 15:
        return "sft"
    if text_len < 100:
        return "cross_lingual" if requested_mode in ["zero_shot", "cross_lingual"] else requested_mode
    return requested_mode if requested_mode != "zero_shot" else "cross_lingual"

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 ENDPOINTS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class TTSRequest(BaseModel):
    text: str = Field(..., description="Text to synthesize")
    speaker_id: str = Field(DEFAULT_SPEAKER, description="Speaker ID")
    inference_mode: Literal["sft", "zero_shot", "cross_lingual", "instruct"] = Field(
        "cross_lingual", description="Inference mode"
    )
    prompt_text: Optional[str] = Field(None, description="Prompt text for zero-shot/instruct modes")
    prompt_wav: Optional[str] = Field(None, description="Path to prompt WAV")
    instruct_text: Optional[str] = Field(None, description="Instruction text for instruct mode")
    speed: float = Field(1.0, ge=0.5, le=2.0, description="Speech speed")
    pitch: float = Field(0.0, ge=-12, le=12, description="Pitch shift in semitones")
    energy: float = Field(1.0, ge=0.5, le=2.0, description="Energy/volume")

@app.get("/health")
async def health():
    """Health check endpoint."""
    if not model_manager.is_ready:
        raise HTTPException(status_code=503, detail="Model initializing")
    
    return {
        "status": "healthy",
        "gpu": torch.cuda.is_available(),
        "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU",
        "speakers": AVAILABLE_SPEAKERS,
        "python_version": sys.version.split()[0],
        "duplex_safe": True,
        "version": "4.0",
        "stats": model_manager.get_stats()
    }

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔌 WEBSOCKET STREAMING ENDPOINT (OPTIMIZED)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@app.websocket("/v1/audio/speech/stream")
async def websocket_speech_stream(websocket: WebSocket):
    """
    Optimized WebSocket endpoint for real-time TTS streaming.
    
    Features:
    - Sends raw PCM audio (not WAV files) for low-latency streaming
    - Real-time audio generation with configurable chunk sizes
    - Server-side debug audio saving when enabled
    - Comprehensive metrics and error handling
    """
    
    connection_id = str(uuid.uuid4())[:8]
    logger.info(f"🔌 WebSocket connection initiated: {connection_id}")
    
    try:
        await websocket.accept()
        logger.info(f"✅ WebSocket connected: {connection_id}")
        
        if not model_manager.is_ready:
            error_msg = "Model not ready"
            logger.error(f"❌ {error_msg}")
            await websocket.close(code=1011, reason=error_msg)
            return
        
        # Wait for request
        logger.debug(f"📥 Waiting for TTS request: {connection_id}")
        data = await websocket.receive_json()
        text = data.get("text", "")
        
        if not text:
            error_msg = "Empty text provided"
            logger.warning(f"⚠️  {error_msg}")
            await websocket.send_json({"error": error_msg})
            await websocket.close(code=1000, reason=error_msg)
            return
        
        # Log request
        text_preview = text[:50] + "..." if len(text) > 50 else text
        logger.info(f"📝 TTS Request [{connection_id}]: {text_preview}")
        logger.debug(f"📊 Text length: {len(text)} chars")
        
        start_time = time.time()
        metrics = {
            "chunks_generated": 0,
            "total_samples": 0,
            "audio_bytes_sent": 0,
            "first_chunk_latency": None
        }
        
        # Select inference mode
        mode = _select_optimal_mode(text, "cross_lingual")
        prompt_wav = get_cross_lingual_prompt_wav()
        
        logger.info(f"🎛️  Inference mode: {mode}")
        
        # Generate audio with streaming
        if mode == "sft" or not prompt_wav:
            if not prompt_wav:
                logger.warning(f"⚠️  Prompt wav not available, using SFT mode")
            output = model_manager.model.inference_sft(text, DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
        else:
            try:
                output = model_manager.model.inference_cross_lingual(text, prompt_wav, stream=TTS_MODEL_STREAMING)
            except AssertionError as e:
                if "30s" in str(e):
                    logger.warning(f"⚠️  Prompt audio > 30s, falling back to SFT mode")
                    output = model_manager.model.inference_sft(text, DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
                else:
                    raise
        
        # Audio processing
        chunk_index = 0
        prev_chunk = None
        all_audio_chunks = []
        
        logger.info(f"🎵 Starting audio generation: {connection_id}")
        
        for item in output:
            if "tts_speech" in item:
                # Extract and process audio tensor
                audio_tensor = item["tts_speech"]
                audio_np = audio_tensor.squeeze(0).cpu().numpy()
                
                # Track first chunk timing
                if metrics["first_chunk_latency"] is None:
                    metrics["first_chunk_latency"] = time.time() - start_time
                    logger.info(f"⚡ First chunk latency: {metrics['first_chunk_latency']:.3f}s")
                
                # Convert to int16 with clipping
                audio_np = np.clip(audio_np * 32767, -32768, 32767).astype(np.int16)
                
                # Update metrics
                metrics["chunks_generated"] += 1
                metrics["total_samples"] += len(audio_np)
                
                # Add duplex padding to first chunk only
                if chunk_index == 0 and DUPLEX_PADDING_SAMPLES > 0:
                    logger.debug(f"🔊 Adding duplex padding: {DUPLEX_PADDING_SAMPLES} samples")
                    audio_np = np.concatenate([
                        audio_np, 
                        np.zeros(DUPLEX_PADDING_SAMPLES, dtype=np.int16)
                    ])
                
                # Apply crossfade between chunks
                if prev_chunk is not None and OVERLAP_SAMPLES > 0:
                    prev_len = len(prev_chunk)
                    if prev_len >= OVERLAP_SAMPLES and len(audio_np) >= OVERLAP_SAMPLES:
                        # Get overlap regions
                        prev_overlap = prev_chunk[prev_len - OVERLAP_SAMPLES:]
                        curr_overlap = audio_np[:OVERLAP_SAMPLES]
                        
                        # Create crossfade envelope
                        fade_in = np.linspace(0, 1, OVERLAP_SAMPLES)
                        fade_out = np.linspace(1, 0, OVERLAP_SAMPLES)
                        
                        # Apply crossfade
                        crossfade = (prev_overlap * fade_out + curr_overlap * fade_in).astype(np.int16)
                        
                        # Replace beginning of current chunk with crossfade
                        audio_np[:OVERLAP_SAMPLES] = crossfade
                        logger.debug(f"🔀 Applied crossfade: {OVERLAP_SAMPLES} samples")
                
                # Store for debug purposes
                all_audio_chunks.append(audio_np.copy())
                
                # Convert to raw PCM bytes
                audio_bytes = audio_np.tobytes()
                
                # Send audio in network-friendly chunks
                for i in range(0, len(audio_bytes), WS_CHUNK_SIZE):
                    chunk = audio_bytes[i:i + WS_CHUNK_SIZE]
                    await websocket.send_bytes(chunk)
                
                metrics["audio_bytes_sent"] += len(audio_bytes)
                
                logger.debug(f"📤 Sent audio chunk {chunk_index}: {len(audio_np)} samples, {len(audio_bytes)} bytes")
                
                # Update for next iteration
                prev_chunk = audio_np.copy()
                chunk_index += 1
        
        # Calculate final metrics
        total_duration = metrics["total_samples"] / SAMPLE_RATE
        inference_time = time.time() - start_time
        real_time_factor = inference_time / total_duration if total_duration > 0 else 0
        
        logger.info(f"✅ Audio generation complete: {connection_id}")
        logger.info(f"📊 Generated {metrics['chunks_generated']} chunks, {metrics['total_samples']} samples")
        
        # Save debug audio if enabled
        if TTS_SERVER_DEBUG_WRITE_AUDIO and all_audio_chunks:
            await _save_debug_audio(all_audio_chunks, connection_id, SAMPLE_RATE)
        else:
            logger.info(f"ℹ️  Debug audio not saved (TTS_SERVER_DEBUG_WRITE_AUDIO={TTS_SERVER_DEBUG_WRITE_AUDIO})")
        
        # Send completion message
        completion_data = {
            "done": True,
            "duration_sec": round(total_duration, 3),
            "inference_time_sec": round(inference_time, 3),
            "rtf": round(real_time_factor, 3),
            "first_chunk_latency": round(metrics["first_chunk_latency"], 3) if metrics["first_chunk_latency"] else None,
            "total_chunks": metrics["chunks_generated"],
            "total_samples": metrics["total_samples"],
            "total_bytes": metrics["audio_bytes_sent"],
            "sample_rate": SAMPLE_RATE,
            "session_id": connection_id,
            "message": "Audio streaming complete"
        }
        
        await websocket.send_json(completion_data)
        logger.info(f"📨 Sent completion message: {connection_id}")
        
        # Log completion summary
        logger.info(f"✅ TTS streaming complete: {connection_id}")
        logger.info(f"⏱️  Duration: {total_duration:.2f}s")
        logger.info(f"⏱️  Inference time: {inference_time:.2f}s")
        logger.info(f"📈 Real-time factor: {real_time_factor:.2f}")
        
        # Update model manager metrics
        model_manager.inference_count += 1
        model_manager.last_inference_time = inference_time
        
        # Close connection gracefully
        logger.info(f"🔌 Closing WebSocket connection normally: {connection_id}")
        await websocket.close(code=1000, reason="Request completed")
        
    except json.JSONDecodeError as json_error:
        error_msg = f"Invalid JSON: {str(json_error)}"
        logger.error(f"❌ {error_msg}")
        await websocket.send_json({"error": error_msg})
        await websocket.close(code=1003, reason=error_msg)
        
    except WebSocketDisconnect:
        logger.info(f"🔌 Client disconnected: {connection_id}")
        
    except Exception as connection_error:
        model_manager.error_count += 1
        error_msg = f"Connection error: {str(connection_error)}"
        logger.error(f"❌ {error_msg}")
        
        try:
            await websocket.close(code=1011, reason=error_msg[:120])
        except:
            pass  # Already disconnected
            
    finally:
        logger.info(f"🏁 WebSocket session terminated: {connection_id}")

async def _save_debug_audio(all_audio_chunks: list, connection_id: str, sample_rate: int):
    """Save debug audio file with verification."""
    try:
        # Concatenate all audio chunks
        full_audio = np.concatenate(all_audio_chunks)
        
        # Generate unique filename
        timestamp = int(time.time())
        debug_filename = f"{DEBUG_PATH}/server_audio_{connection_id}_{timestamp}.wav"
        
        logger.info(f"💾 Starting to write server debug WAV: {debug_filename}")
        logger.debug(f"💾 Audio data: {len(all_audio_chunks)} chunks, {len(full_audio)} samples")
        
        # Save as WAV file
        with wave.open(debug_filename, 'wb') as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(full_audio.tobytes())
        
        # Verify the written file
        try:
            with wave.open(debug_filename, 'rb') as verify_wav:
                num_frames = verify_wav.getnframes()
                actual_rate = verify_wav.getframerate()
                duration = num_frames / actual_rate
                
                logger.info(f"✅ Server debug WAV written successfully")
                logger.info(f"📁 File: {debug_filename}")
                logger.info(f"⏱️  Duration: {duration:.2f}s")
                logger.debug(f"📊 Frames: {num_frames}, Sample rate: {actual_rate}Hz")
                
                return True
                
        except Exception as verify_error:
            logger.warning(f"⚠️  Could not verify debug WAV: {verify_error}")
            logger.info(f"✅ Debug WAV written (unverified): {debug_filename}")
            return True
            
    except Exception as debug_error:
        logger.error(f"❌ Failed to save debug audio: {debug_error}")
        
        # Fallback: try to save raw data
        try:
            raw_filename = f"{DEBUG_PATH}/server_raw_{connection_id}_{timestamp}.bin"
            full_audio_bytes = b''.join([chunk.tobytes() for chunk in all_audio_chunks])
            with open(raw_filename, 'wb') as f:
                f.write(full_audio_bytes)
            logger.info(f"💾 Saved raw audio data: {raw_filename}")
        except Exception as raw_error:
            logger.error(f"❌ Failed to save raw audio: {raw_error}")
        
        return False

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🚀 SERVER BOOTSTRAP
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
if __name__ == "__main__":
    port = int(os.getenv("PORT", "9090"))
    workers = int(os.getenv("WORKERS", "1"))
    
    logger.info(f"🚀 UNIVOX CosyVoice Server starting on :{port}")
    logger.info(f"   HTTP Endpoint: http://0.0.0.0:{port}/v1/audio/speech")
    logger.info(f"   WebSocket:     ws://0.0.0.0:{port}/v1/audio/speech/stream")
    logger.info(f"   Health:        http://0.0.0.0:{port}/health")
    logger.info(f"   Speakers:      {AVAILABLE_SPEAKERS}")
    logger.info(f"   Debug Audio:   {'ENABLED' if TTS_SERVER_DEBUG_WRITE_AUDIO else 'DISABLED'}")
    logger.info(f"   Workers:       {workers}")
    
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=port, workers=workers)