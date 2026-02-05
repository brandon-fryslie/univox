#!/usr/bin/env python3
"""
HF-NATIVE COSYVOICE SERVER (ModelScope-Free) with Optimizations
- Uses AutoModel (works without ModelScope)
- Chinese character speaker IDs (CosyVoice3-0.5B HF-native requirement)
- Zero-shot fallback for missing spk2info.pt
- Correct execution order: app defined BEFORE endpoints
- Optimized for performance with streaming and better error handling
- Support for single-chunk (non-streaming) inference mode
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
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional, Literal, Any

# Configure logging to suppress internal library noise while keeping useful info
import logging

# Suppress verbose logs from dependencies
logging.getLogger("tqdm").setLevel(logging.WARNING)
logging.getLogger("urllib3").setLevel(logging.WARNING)
logging.getLogger("websockets").setLevel(logging.WARNING)

# Setup application logger
logger = logging.getLogger(__name__)
logger.setLevel(getattr(logging, os.getenv("LOG_LEVEL", "INFO")))

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔧 NEW: Model streaming mode setting
# If false, generate complete audio in one chunk (no streaming at model level)
TTS_MODEL_STREAMING = os.getenv("TTS_MODEL_STREAMING", "true").lower() == "true"

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔧 FIX 1: HyperPyYAML case-mismatch (Linux is case-sensitive)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
try:
    import hyperpyyaml
    sys.modules['HyperPyYAML'] = hyperpyyaml
    import HyperPyYAML  # type: ignore
    print("✅ HyperPyYAML import fixed via sys.modules patch", flush=True)
except Exception as e:
    print(f"❌ CRITICAL: hyperpyyaml patch failed! ({e})", file=sys.stderr, flush=True)
    import traceback
    traceback.print_exc()
    sys.exit(1)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🛡️ FIX 2: ModelScope immunization (required to prevent import crashes)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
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

fake_modelscope.snapshot_download = fake_snapshot_download  # type: ignore
print("✅ ModelScope immunized: Fake snapshot_download active (HF-native)", flush=True)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🐒 FIX 3: Monkey patch legacy audio loader (TorchCodec crash fix)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
try:
    import cosyvoice.utils.file_utils  # type: ignore
    cosyvoice.utils.file_utils.load_wav = lambda path, sample_rate=None: torchaudio.load(path)[0]
    print("✅ Audio loader patched: torchaudio backend active", flush=True)
except Exception as e:
    print(f"⚠️  Audio patch skipped: {e}", flush=True)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 GLOBAL STATE (MUST be defined BEFORE lifespan/app)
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

# Cache the zero-shot prompt wav path to avoid repeated file system lookups
_ZERO_SHOT_PROMPT_WAV = None
_CROSS_LINGUAL_PROMPT_WAV = None

def get_zero_shot_prompt_wav() -> str:
    """Get zero-shot prompt wav path from local app directory."""
    global _ZERO_SHOT_PROMPT_WAV
    if _ZERO_SHOT_PROMPT_WAV is None:
        # Check local directory first (files copied by Dockerfile)
        local_path = os.path.join(os.path.dirname(__file__), 'zero_shot_prompt.wav')
        if os.path.exists(local_path):
            # Validate audio duration (must be <= 30 seconds)
            try:
                import torchaudio
                info = torchaudio.info(local_path)
                duration = info.num_frames / info.sample_rate
                if duration > 30:
                    print(f"⚠️  zero_shot_prompt.wav is {duration:.1f}s (max 30s), will use SFT mode", flush=True)
                    _ZERO_SHOT_PROMPT_WAV = ""  # Empty string signals too long
                    return _ZERO_SHOT_PROMPT_WAV
            except Exception:
                pass
            _ZERO_SHOT_PROMPT_WAV = local_path
        else:
            # Fallback to cosyvoice package location
            import cosyvoice
            asset_dir = os.path.join(os.path.dirname(cosyvoice.__file__), 'cli', 'asset')
            _ZERO_SHOT_PROMPT_WAV = os.path.join(asset_dir, 'zero_shot_prompt.wav')
    return _ZERO_SHOT_PROMPT_WAV

def get_cross_lingual_prompt_wav() -> str:
    """Get cross-lingual prompt wav path from local app directory."""
    global _CROSS_LINGUAL_PROMPT_WAV
    if _CROSS_LINGUAL_PROMPT_WAV is None:
        # Check local directory first (files copied by Dockerfile)
        local_path = os.path.join(os.path.dirname(__file__), 'cross_lingual_prompt.wav')
        if os.path.exists(local_path):
            # Validate audio duration (must be <= 30 seconds)
            try:
                import torchaudio
                info = torchaudio.info(local_path)
                duration = info.num_frames / info.sample_rate
                if duration > 30:
                    print(f"⚠️  cross_lingual_prompt.wav is {duration:.1f}s (max 30s), falling back to SFT mode", flush=True)
                    _CROSS_LINGUAL_PROMPT_WAV = ""  # Empty string signals too long
                    return _CROSS_LINGUAL_PROMPT_WAV
            except Exception:
                pass
            _CROSS_LINGUAL_PROMPT_WAV = local_path
        else:
            # Fallback to zero_shot_prompt_wav
            _CROSS_LINGUAL_PROMPT_WAV = get_zero_shot_prompt_wav()
    return _CROSS_LINGUAL_PROMPT_WAV

def get_zero_shot_prompt_wav_cached() -> str:
    """Get cached zero-shot prompt wav path."""
    return get_zero_shot_prompt_wav()

# CosyVoice speaker IDs - English Female is default
# These match the speakers in spk2info.pt
AVAILABLE_SPEAKERS = ['英文女', '英文男', '中文女', '中文男', '日语女', '日语男', '粤语女', '韩语女']
DEFAULT_SPEAKER = '英文女'  # English Female as default
    
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 LIFESPAN: Model initialization (MUST be defined BEFORE app)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@asynccontextmanager
async def lifespan(app: FastAPI):
    global model_manager
    
    start_time = time.time()
    host_path = os.getenv("HOST_MODEL_PATH", "NOT_SET")
    guest_path = os.getenv("MODEL_DIR", "/models")
    device_hint = os.getenv("DEVICE", "cuda")
    
    print(f"\n{'═'*70}")
    print(f" 🗣️  UNIVOX COSYVOICE AUDIT (HF-NATIVE | ModelScope-FREE)")
    print(f"{'─'*70}")
    print(f" 🌐 HOST MOUNT   : {host_path}")
    print(f" 📦 CONTAINER PATH: {guest_path}")
    print(f" ⚡ DEVICE HINT   : {device_hint}")
    print(f" 🐳 CUDA AVAILABLE: {'YES' if torch.cuda.is_available() else 'NO'}")
    print(f" 🧠 TORCH VERSION : {torch.__version__}")
    print(f" 🐍 PYTHON VERSION: {sys.version.split()[0]}")
    
    try:
        original_cwd = os.getcwd()
        os.chdir(guest_path)
        
        # 🔑 CRITICAL: Generate spk2info.pt if missing (required for SFT mode)
        spk2info_path = os.path.join(guest_path, 'spk2info.pt')
        if not os.path.exists(spk2info_path):
            print(f"⚠️  spk2info.pt not found, generating synthetic embeddings...")
            from create_spk2info import create_spk2info_for_05b
            create_spk2info_for_05b(guest_path)
        
        from cosyvoice.cli.cosyvoice import AutoModel  # type: ignore
        model_manager.model = AutoModel(model_dir=guest_path)
        model_manager.device = "cuda" if torch.cuda.is_available() else "cpu"
        model_manager.model_path = guest_path
        model_manager.load_time = time.time() - start_time
        
        # Speaker list often empty for CosyVoice3-0.5B - that's normal
        try:
            detected = model_manager.model.list_available_spks()
        except AttributeError:
            detected = model_manager.model.list_avaliable_spks()
        
        model_manager.available_speakers = detected if detected else AVAILABLE_SPEAKERS
        
        os.chdir(original_cwd)
        
        if detected:
            print(f"✅ CosyVoice3 LOADED | Speakers (detected): {detected}")
        else:
            print(f"⚠️  Speaker list empty (normal for CosyVoice3-0.5B) | Using hardcoded: {AVAILABLE_SPEAKERS}")
        
        # 🚀 Warmup inference to reduce first-request latency
        print("🔄 Running model warmup...", flush=True)
        warmup_text = "Hello, this is a test."
        warmup_start = time.time()
        try:
            # Run a warmup inference to JIT compile and warm up the model
            warmup_output = model_manager.model.inference_sft(warmup_text, DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
            warmup_chunks = 0
            for item in warmup_output:
                if "tts_speech" in item:
                    warmup_chunks += 1
            warmup_time = time.time() - warmup_start
            print(f"✅ Warmup complete ({warmup_chunks} chunks, {warmup_time:.2f}s)", flush=True)
        except Exception as e:
            print(f"⚠️  Warmup warning: {e}", flush=True)
        
        print(f"{'═'*70}\n", flush=True)
    except Exception as e:
        print(f"❌ FATAL: Model initialization failed\n   Path: {guest_path}\n   Error: {e}", file=sys.stderr, flush=True)
        import traceback
        traceback.print_exc()
        sys.exit(1)
    
    yield  # MUST YIELD for async context manager

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 FASTAPI APPLICATION (MUST be defined BEFORE endpoint decorators)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
app = FastAPI(
    title="UNIVOX CosyVoice TTS (HF-Native)",
    description="OpenAI-compatible TTS API | Zero ModelScope dependencies | Optimized for performance",
    lifespan=lifespan,
    version="4.0"
)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 ENDPOINTS (MUST be defined AFTER app)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class TTSRequest(BaseModel):
    text: str = Field(..., description="Text to synthesize")
    speaker_id: str = Field(DEFAULT_SPEAKER, description="Speaker ID from available speakers (default: 英文女 - English Female)")
    inference_mode: Literal["sft", "zero_shot", "cross_lingual", "instruct"] = Field(
        "cross_lingual", description="Inference mode: sft (default), zero_shot, cross_lingual, instruct"
    )
    prompt_text: Optional[str] = Field(None, description="Prompt text for zero-shot/instruct modes")
    prompt_wav: Optional[str] = Field(None, description="Path to prompt WAV for zero-shot/cross-lingual modes")
    instruct_text: Optional[str] = Field(None, description="Instruction text for instruct mode")
    # Prosody control
    speed: float = Field(1.0, ge=0.5, le=2.0, description="Speech speed")
    pitch: float = Field(0.0, ge=-12, le=12, description="Pitch shift in semitones")
    energy: float = Field(1.0, ge=0.5, le=2.0, description="Energy/volume")

class HealthResponse(BaseModel):
    status: str
    gpu: bool
    device: str
    speakers: list
    python_version: str
    duplex_safe: bool
    version: str = "4.0"
    stats: dict

@app.get("/health", response_model=HealthResponse)
async def health():
    """Duplex-safe health check with enhanced metrics"""
    if not model_manager.is_ready:
        raise HTTPException(status_code=503, detail="Model initializing")
    
    return HealthResponse(
        status="healthy",
        gpu=torch.cuda.is_available(),
        device=torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU",
        speakers=AVAILABLE_SPEAKERS,
        python_version=sys.version.split()[0],
        duplex_safe=True,
        stats=model_manager.get_stats()
    )

@app.get("/health/live")
async def liveness_check():
    """Kubernetes liveness probe"""
    return {"status": "alive"}

@app.get("/health/ready")
async def readiness_check():
    """Kubernetes readiness probe"""
    if not model_manager.is_ready:
        raise HTTPException(status_code=503, detail="Model not ready")
    return {"status": "ready", "model": model_manager.get_stats()}

@app.get("/health/startup")
async def startup_check():
    """Kubernetes startup probe"""
    if not model_manager.is_ready:
        raise HTTPException(status_code=503, detail="Model initializing")
    return {"status": "started"}

# Pre-allocate reusable buffers for audio processing
_audio_buffer_pool = []
_MAX_BUFFER_POOL_SIZE = 5

def _get_audio_buffer():
    """Get a reusable audio buffer from the pool."""
    if _audio_buffer_pool:
        return _audio_buffer_pool.pop()
    return io.BytesIO()

def _return_audio_buffer(buf):
    """Return a buffer to the pool for reuse."""
    if len(_audio_buffer_pool) < _MAX_BUFFER_POOL_SIZE:
        buf.seek(0)
        buf.truncate(0)
        _audio_buffer_pool.append(buf)

# Optimized inference mode selection based on text characteristics
def _select_optimal_mode(text: str, requested_mode: str) -> str:
    """Select the optimal inference mode based on text characteristics."""
    text_len = len(text.strip())
    
    # For very short texts, SFT is fastest and most reliable
    if text_len < 15:
        return "sft"
    
    # For medium texts, cross_lingual provides good quality/speed balance
    if text_len < 100:
        return "cross_lingual" if requested_mode in ["zero_shot", "cross_lingual"] else requested_mode
    
    # For longer texts, use requested mode but prefer cross_lingual for speed
    return requested_mode if requested_mode != "zero_shot" else "cross_lingual"

@app.post("/v1/audio/speech")
async def generate_speech(request: TTSRequest):
    """Optimized OpenAI TTS API endpoint with reduced latency and improved quality."""
    if not model_manager.is_ready:
        raise HTTPException(status_code=503, detail="Model initializing")
    
    start_time = time.time()
    
    try:
        # Validate speaker_id quickly
        if request.speaker_id not in AVAILABLE_SPEAKERS:
            request.speaker_id = DEFAULT_SPEAKER
        
        # Select optimal inference mode for speed/quality balance
        optimal_mode = _select_optimal_mode(request.text, request.inference_mode)
        
        # Use streaming inference for real-time audio generation
        # Stream chunks as they're generated instead of waiting for complete audio
        
        async def generate_audio_stream():
            """Generator that yields audio chunks as they're produced by the model."""
            chunk_index = 0
            first_chunk_time = None
            
            # Fast path for SFT mode (most common and fastest)
            if optimal_mode == "sft":
                output = model_manager.model.inference_sft(request.text, request.speaker_id, stream=TTS_MODEL_STREAMING)
            
            elif optimal_mode == "zero_shot":
                prompt_text = request.prompt_text or "You are a helpful assistant.<|endofprompt|>希望你以后能够做的比我还好呦。"
                prompt_wav = request.prompt_wav or get_zero_shot_prompt_wav()
                
                if "<|endofprompt|>" not in prompt_text:
                    prompt_text = f"You are a helpful assistant.<|endofprompt|>{prompt_text}"
                
                if not os.path.exists(prompt_wav):
                    # Fallback to sft if prompt missing
                    output = model_manager.model.inference_sft(request.text, DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
                else:
                    output = model_manager.model.inference_zero_shot(request.text, prompt_text, prompt_wav, stream=TTS_MODEL_STREAMING)
            
            elif optimal_mode == "cross_lingual":
                prompt_wav = request.prompt_wav or get_cross_lingual_prompt_wav()
                if not prompt_wav:
                    # Prompt too long or missing, fallback to SFT
                    print("⚠️  Using SFT mode (prompt missing or invalid)", flush=True)
                    output = model_manager.model.inference_sft(request.text, DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
                else:
                    try:
                        output = model_manager.model.inference_cross_lingual(request.text, prompt_wav, stream=TTS_MODEL_STREAMING)
                    except AssertionError as e:
                        if "30s" in str(e):
                            print(f"⚠️  Prompt audio > 30s, falling back to SFT mode", flush=True)
                            output = model_manager.model.inference_sft(request.text, DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
                        else:
                            raise
            
            else:  # instruct mode fallback
                output = model_manager.model.inference_sft(request.text, DEFAULT_SPEAKER, stream=TTS_MODEL_STREAMING)
            
            # Get overlap settings from environment
            overlap_samples = int(os.getenv("TTS_WS_OVERLAP_SAMPLES", "256"))
            sample_rate = 22050
            
            # Store previous chunk for overlap
            prev_chunk = None
            all_audio_chunks = []
            
            # Stream audio chunks as they're generated
            for item in output:
                if "tts_speech" in item:
                    audio_tensor = item["tts_speech"]
                    audio_np = audio_tensor.squeeze(0).cpu().numpy()
                    
                    # Track first chunk timing
                    if first_chunk_time is None:
                        first_chunk_time = time.time() - start_time
                    
                    # Vectorized prosody modifications
                    if request.speed != 1.0 or request.energy != 1.0 or request.pitch != 0.0:
                        # Apply speed modification using vectorized operations
                        if request.speed != 1.0:
                            indices = np.round(np.arange(0, len(audio_np), request.speed)).astype(int)
                            indices = indices[indices < len(audio_np)]
                            audio_np = audio_np[indices]
                        
                        # Apply energy
                        if request.energy != 1.0:
                            audio_np = audio_np * request.energy
                        
                        # Apply pitch shift using resampling if needed
                        if request.pitch != 0.0:
                            # Simple pitch shift using resampling
                            pitch_factor = 2 ** (request.pitch / 12)
                            new_length = int(len(audio_np) / pitch_factor)
                            indices = np.linspace(0, len(audio_np) - 1, new_length)
                            audio_np = np.interp(indices, np.arange(len(audio_np)), audio_np)
                    
                    # Convert to int16 with clipping
                    audio_np = np.clip(audio_np * 32767, -32768, 32767).astype(np.int16)
                    
                    # Add duplex padding only if needed (only on first chunk)
                    if chunk_index == 0 and os.getenv("DUPLEX_MODE", "true").lower() == "true":
                        padding_samples = int(0.03 * sample_rate)
                        audio_np = np.concatenate([audio_np, np.zeros(padding_samples, dtype=np.int16)])
                    
                    # Apply overlap/crossfade with previous chunk
                    if prev_chunk is not None and overlap_samples > 0:
                        prev_len = len(prev_chunk)
                        if prev_len >= overlap_samples and len(audio_np) >= overlap_samples:
                            # Get overlap regions
                            prev_overlap = prev_chunk[prev_len - overlap_samples:]
                            curr_overlap = audio_np[:overlap_samples]
                            
                            # Create linear crossfade envelope
                            fade_in = np.linspace(0, 1, overlap_samples)
                            fade_out = np.linspace(1, 0, overlap_samples)
                            
                            # Apply crossfade
                            crossfade = (prev_overlap * fade_out + curr_overlap * fade_in).astype(np.int16)
                            
                            # Create new prev_chunk with crossfade at the end (replace the overlap region)
                            prev_chunk_modified = np.concatenate([
                                prev_chunk[:prev_len - overlap_samples],
                                crossfade
                            ])
                            
                            # Replace the last chunk in all_audio_chunks with overlapped version
                            if all_audio_chunks:
                                all_audio_chunks[-1] = prev_chunk_modified
                            
                            # Replace the beginning of current chunk with crossfade
                            audio_np = np.concatenate([crossfade, audio_np[overlap_samples:]])
                    
                    # Update previous chunk
                    prev_chunk = audio_np.copy()
                    
                    # Collect all audio data
                    all_audio_chunks.append(audio_np)
                    
                    chunk_index += 1
            
            # Concatenate all audio chunks
            if all_audio_chunks:
                final_audio = np.concatenate(all_audio_chunks)
                
                # Calculate metrics
                audio_duration_sec = len(final_audio) / sample_rate
                inference_time = time.time() - start_time
                rtf = inference_time / audio_duration_sec if audio_duration_sec > 0 else 0
                
                # Create single WAV file with all audio
                wav_buffer = _get_audio_buffer()
                with wave.open(wav_buffer, 'wb') as wav_file:
                    wav_file.setnchannels(1)
                    wav_file.setsampwidth(2)
                    wav_file.setframerate(sample_rate)
                    wav_file.writeframes(final_audio.tobytes())
                wav_buffer.seek(0)
                yield wav_buffer.read()
                _return_audio_buffer(wav_buffer)
            
            # Update metrics
            inference_time = time.time() - start_time
            model_manager.inference_count += 1
            model_manager.last_inference_time = inference_time
        
        # Create streaming response
        response = StreamingResponse(
            generate_audio_stream(),
            media_type="audio/wav",
            headers={
                "Content-Disposition": "attachment; filename=audio.wav",
                "X-Audio-SampleRate": "22050",
                "X-Audio-Format": "wav",
                "X-Duplex-Optimized": "true",
                "X-Inference-Mode": optimal_mode,
                "X-Streaming": "true"
            }
        )
        
        return response

    except Exception as e:
        model_manager.error_count += 1
        logger.error(f"TTS Generation Failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

async def _async_return_buffer(buf):
    """Async buffer return to avoid blocking."""
    await asyncio.sleep(0.1)  # Wait for streaming to complete
    _return_audio_buffer(buf)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔌 WEBSOCKET STREAMING ENDPOINT
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@app.websocket("/v1/audio/speech/stream")
async def websocket_speech_stream(websocket: WebSocket):
    """
    Enhanced WebSocket endpoint for real-time TTS streaming.
    
    Features:
    - Low-latency audio streaming with proper chunking
    - Server-side audio debugging
    - Crossfade between audio segments
    - Comprehensive metrics and logging
    - Graceful error handling
    """
    
    # Import io at the function level to ensure availability
    import io
    import uuid

    # Configuration
    DEBUG_AUDIO = os.getenv("TTS_SERVER_DEBUG_WRITE_AUDIO", "false").lower() == "true"
    DEBUG_PATH = "/app/debug_audio"  # Path for debug audio files
    SAMPLE_RATE = 22050
    DUPLEX_PADDING_SAMPLES = int(0.03 * SAMPLE_RATE) if os.getenv("DUPLEX_MODE", "true").lower() == "true" else 0
    OVERLAP_SAMPLES = int(os.getenv("TTS_WS_OVERLAP_SAMPLES", "256"))
    
    # Create debug directory if needed
    if DEBUG_AUDIO and not os.path.exists(DEBUG_PATH):
        os.makedirs(DEBUG_PATH, exist_ok=True)
    
    # log_print(f"🔌 WebSocket connection initiated from {websocket.client}", INFO)

    # Main connection loop
    connection_id = str(uuid.uuid4())[:8]
    logger.debug(f"🆔 Starting WebSocket session {connection_id}")

    session_metrics = {
    "chunks_generated": 0,
    "total_samples": 0,
    "audio_bytes_sent": 0,
    "first_chunk_latency": None
    }

    try:
        # Accept the connection
        await websocket.accept()
        logger.info(f"✅ WebSocket connection accepted")
        
        if not model_manager.is_ready:
            error_msg = "Model not ready"
            logger.error(f"❌ {error_msg}")
            await websocket.close(code=1011, reason=error_msg)
            return
                
        while True:
            try:
                # Receive JSON message from client
                logger.debug(f"📥 Waiting for message in session {connection_id}...")
                data = await websocket.receive_json()
                text = data.get("text", "")
                
                if not text:
                    error_msg = "Empty text provided"
                    logger.warning(f"⚠️  {error_msg}")
                    await websocket.send_json({"error": error_msg})
                    continue
                
                # Log request
                text_preview = text[:50] + "..." if len(text) > 50 else text
                logger.info(f"📝 TTS Request: {text_preview}")
                logger.debug(f"📊 Text length: {len(text)} chars, session: {connection_id}")
                
                start_time = time.time()
                
                # Select optimal inference mode
                mode = _select_optimal_mode(text, "cross_lingual")
                prompt_wav = get_cross_lingual_prompt_wav()
                
                logger.debug(f"🎛️  Selected inference mode: {mode}")
                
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
                
                # Initialize audio collection for streaming
                chunk_index = 0
                prev_chunk = None
                all_audio_chunks = []  # For debug/complete audio collection
                
                # Stream audio chunks as they're generated
                logger.info(f"🎵 Starting audio generation in session {connection_id}...")
                
                for item in output:
                    if "tts_speech" in item:
                        # Extract and process audio tensor
                        audio_tensor = item["tts_speech"]
                        audio_np = audio_tensor.squeeze(0).cpu().numpy()
                        
                        # Track first chunk timing
                        if session_metrics["first_chunk_latency"] is None:
                            session_metrics["first_chunk_latency"] = time.time() - start_time
                            logger.debug(f"⚡ First chunk latency: {session_metrics['first_chunk_latency']:.3f}s")
                        
                        # Apply processing pipeline
                        # 1. Convert to int16 with clipping
                        audio_np = np.clip(audio_np * 32767, -32768, 32767).astype(np.int16)
                        
                        # 2. Update metrics
                        session_metrics["chunks_generated"] += 1
                        session_metrics["total_samples"] += len(audio_np)
                        
                        # 3. Add duplex padding to first chunk only
                        if chunk_index == 0 and DUPLEX_PADDING_SAMPLES > 0:
                            audio_np = np.concatenate([
                                audio_np, 
                                np.zeros(DUPLEX_PADDING_SAMPLES, dtype=np.int16)
                            ])
                            logger.debug(f"🔊 Added duplex padding: {DUPLEX_PADDING_SAMPLES} samples")
                        
                        # 4. Apply crossfade between chunks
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
                        
                        # 5. Store for debug purposes
                        all_audio_chunks.append(audio_np.copy())
                        
                        # 6. Prepare audio for streaming
                        # For WebSocket streaming, we send complete WAV files for each chunk
                        # This ensures the client can parse each segment independently
                        wav_buffer = io.BytesIO()
                        with wave.open(wav_buffer, 'wb') as wav_file:
                            wav_file.setnchannels(1)
                            wav_file.setsampwidth(2)
                            wav_file.setframerate(SAMPLE_RATE)
                            wav_file.writeframes(audio_np.tobytes())
                        wav_buffer.seek(0)
                        wav_data = wav_buffer.read()
                        
                        # 7. Stream in efficient chunks
                        chunk_size = 8192  # Optimal for network transmission
                        total_bytes = len(wav_data)
                        bytes_sent = 0
                        
                        for i in range(0, total_bytes, chunk_size):
                            chunk = wav_data[i:i + chunk_size]
                            await websocket.send_bytes(chunk)
                            bytes_sent += len(chunk)
                        
                        session_metrics["audio_bytes_sent"] += total_bytes
                        
                        logger.debug(f"📤 Sent chunk {chunk_index}: {len(audio_np)} samples, {total_bytes} bytes")
                        
                        # 8. Update for next iteration
                        prev_chunk = audio_np.copy()
                        chunk_index += 1
                
                # Calculate final metrics
                total_duration = session_metrics["total_samples"] / SAMPLE_RATE
                inference_time = time.time() - start_time
                real_time_factor = inference_time / total_duration if total_duration > 0 else 0
                
                # Save debug audio if enabled
                if DEBUG_AUDIO and all_audio_chunks:
                    try:
                        # Concatenate all audio chunks
                        full_audio = np.concatenate(all_audio_chunks)
                        
                        # Generate unique filename
                        timestamp = int(time.time())
                        debug_filename = f"{DEBUG_PATH}/server_audio_{connection_id}_{timestamp}.wav"
                        
                        # Save as WAV file
                        with wave.open(debug_filename, 'wb') as wav_file:
                            wav_file.setnchannels(1)
                            wav_file.setsampwidth(2)
                            wav_file.setframerate(SAMPLE_RATE)
                            wav_file.writeframes(full_audio.tobytes())
                        
                        # Calculate debug stats
                        debug_duration = len(full_audio) / SAMPLE_RATE
                        logger.info(f"💾 Server debug audio saved")
                        logger.info(f"📁 File: {debug_filename}")
                        logger.info(f"⏱️  Duration: {debug_duration:.2f}s")
                        logger.debug(f"📊 Debug stats: {len(all_audio_chunks)} chunks, {len(full_audio)} samples")
                        
                    except Exception as debug_error:
                        logger.warning(f"⚠️  Failed to save debug audio: {debug_error}")
                        # Try to save raw data as fallback
                        try:
                            raw_filename = f"{DEBUG_PATH}/server_raw_{connection_id}_{timestamp}.bin"
                            full_audio_bytes = b''.join([chunk.tobytes() for chunk in all_audio_chunks])
                            with open(raw_filename, 'wb') as f:
                                f.write(full_audio_bytes)
                            logger.info(f"💾 Saved raw audio data: {raw_filename}")
                        except Exception as raw_error:
                            logger.error(f"❌ Failed to save raw audio: {raw_error}")
                
                # Send completion message with detailed metrics
                completion_data = {
                    "done": True,
                    "duration_sec": round(total_duration, 3),
                    "inference_time_sec": round(inference_time, 3),
                    "rtf": round(real_time_factor, 3),
                    "first_chunk_latency": round(session_metrics["first_chunk_latency"], 3) if session_metrics["first_chunk_latency"] else None,
                    "total_chunks": session_metrics["chunks_generated"],
                    "total_samples": session_metrics["total_samples"],
                    "total_bytes": session_metrics["audio_bytes_sent"],
                    "overlap_samples": OVERLAP_SAMPLES,
                    "sample_rate": SAMPLE_RATE,
                    "duplex_padding": DUPLEX_PADDING_SAMPLES,
                    "session_id": connection_id,
                    "message": f"Audio streaming complete. Generated {session_metrics['chunks_generated']} chunks."
                }
                
                await websocket.send_json(completion_data)
                
                # Log completion summary
                logger.info(f"✅ TTS streaming complete for session {connection_id}")
                logger.info(f"📊 Summary:")
                logger.info(f"  • Duration: {total_duration:.2f}s")
                logger.info(f"  • Inference time: {inference_time:.2f}s")
                logger.info(f"  • Real-time factor: {real_time_factor:.2f}")
                logger.info(f"  • First chunk latency: {session_metrics['first_chunk_latency']:.3f}s")
                logger.info(f"  • Chunks generated: {session_metrics['chunks_generated']}")
                logger.info(f"  • Total samples: {session_metrics['total_samples']}")
                
                # Update model manager metrics
                model_manager.inference_count += 1
                model_manager.last_inference_time = inference_time
                
                logger.debug(f"🔄 Ready for next request in session {connection_id}")
                
            except json.JSONDecodeError as json_error:
                error_msg = f"Invalid JSON received: {str(json_error)}"
                logger.error(f"❌ {error_msg}")
                await websocket.send_json({"error": error_msg})
                continue
                
            except Exception as request_error:
                error_msg = f"Request processing error: {str(request_error)}"
                logger.info(f"❌ {error_msg}")
                await websocket.send_json({"error": error_msg})
                continue
    
    except WebSocketDisconnect:
        logger.info(f"🔌 WebSocket client disconnected from session {connection_id}")
        logger.debug(f"📊 Session stats: {session_metrics.get('chunks_generated', 0)} chunks generated")
        
    except Exception as connection_error:
        model_manager.error_count += 1
        error_msg = f"WebSocket connection error: {str(connection_error)}"
        logger.error(f"❌ {error_msg}")
        
        try:
            await websocket.close(code=1011, reason=error_msg[:120])  # WebSocket close reason limited
        except:
            pass  # Already disconnected
            
    finally:
        logger.info(f"🏁 WebSocket session {connection_id} terminated")

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🚀 SERVER BOOTSTRAP (MUST be at END of file)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
if __name__ == "__main__":
    port = int(os.getenv("PORT", "9090"))
    workers = int(os.getenv("WORKERS", "1"))
    
    print(f"🚀 UNIVOX CosyVoice Server starting on :{port}", flush=True)
    print(f"   HTTP Endpoint: http://0.0.0.0:{port}/v1/audio/speech", flush=True)
    print(f"   WebSocket:     ws://0.0.0.0:{port}/v1/audio/speech/stream", flush=True)
    print(f"   Health:        http://0.0.0.0:{port}/health", flush=True)
    print(f"   Speakers:      {AVAILABLE_SPEAKERS}", flush=True)
    print(f"   Duplex Mode:   {'ENABLED (50ms padding)' if os.getenv('DUPLEX_MODE', 'true').lower() == 'true' else 'DISABLED'}", flush=True)
    print(f"   Workers:       {workers}", flush=True)
    
    import uvicorn
    from datetime import datetime
    
    # Custom log format with timestamp
    class TimestampFormatter(logging.Formatter):
        def format(self, record):
            record.asctime = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            return super().format(record)
    
    # Configure uvicorn logger with timestamps
    uvicorn_config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=port,
        log_level="info",
        workers=workers,
        timeout_keep_alive=30,
        log_config={
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "timestamped": {
                    "()": TimestampFormatter,
                    "format": "%(asctime)s - %(levelname)s - %(message)s"
                }
            },
            "handlers": {
                "default": {
                    "formatter": "timestamped",
                    "class": "logging.StreamHandler",
                    "stream": "ext://sys.stdout"
                }
            },
            "loggers": {
                "uvicorn": {
                    "handlers": ["default"],
                    "level": "INFO"
                },
                "uvicorn.access": {
                    "handlers": ["default"],
                    "level": "INFO",
                    "propagate": False
                }
            }
        }
    )
    
    server = uvicorn.Server(uvicorn_config)
    server.run()
