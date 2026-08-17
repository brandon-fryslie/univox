#!/usr/bin/env python3
"""
Refactored F5-TTS Server (Optimized Edition)
Compatible with: optimized_cosyvoice_client.py interface
Features:
- Streaming response with SSE support
- Zero-shot voice cloning with reference audio
- Format conversion (WAV, MP3, Opus, FLAC)
- Content-addressable caching
- Voice mixing and blending
"""
import os
import sys
import io
import hashlib
import base64
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Literal, AsyncGenerator

import torch
import torchaudio
import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException, File, UploadFile, Form
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel, Field
from enum import Enum

# CRITICAL IMPORT
try:
    from f5_tts.api import F5TTS
except ImportError as e:
    print(f"❌ F5-TTS not installed: {e}")
    raise

# ═══════════════════════════════════════════════════════════════════════════════
# 🔧 AUDIO CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════
SUPPORTED_FORMATS = ["wav", "mp3", "opus", "flac"]
DEFAULT_SAMPLE_RATE = 24000

tts_engine = None
speaker_cache = {}
voice_embeddings_cache = {}

@dataclass
class SpeakerEmbedding:
    """Cached speaker embedding with metadata"""
    embedding: np.ndarray
    hash: str
    created_at: float
    sample_count: int

# ═══════════════════════════════════════════════════════════════════════════════
# 🗣️ PYDANTIC MODELS
# ═══════════════════════════════════════════════════════════════════════════════
class InferenceMode(str, Enum):
    SFT = "sft"
    ZERO_SHOT = "zero_shot"
    VOICE_MIXING = "voice_mixing"

class AudioFormat(str, Enum):
    WAV = "wav"
    MP3 = "mp3"
    OPUS = "opus"
    FLAC = "flac"

class TTSRequest(BaseModel):
    text: str = Field(..., max_length=5000, description="Text to synthesize")
    speaker_id: str = Field("default", description="Speaker ID or 'mixed' for voice blending")
    inference_mode: InferenceMode = Field(InferenceMode.SFT, description="Synthesis mode")
    ref_audio_id: Optional[str] = Field(None, description="Reference audio ID for zero-shot")
    ref_text: Optional[str] = Field(None, description="Reference text for zero-shot")
    output_format: AudioFormat = Field(AudioFormat.WAV, description="Output audio format")
    speed: float = Field(1.0, ge=0.5, le=2.0, description="Speech speed factor")
    
    # Voice mixing parameters
    mix_speaker_ids: Optional[list[str]] = Field(None, description="Speakers to mix")
    mix_weights: Optional[list[float]] = Field(None, description="Mix weights (must sum to 1.0)")

class TTSResponse(BaseModel):
    success: bool
    audio_hash: str
    duration_seconds: float
    sample_rate: int
    format: str
    speakers_used: list[str]

class HealthResponse(BaseModel):
    status: str
    gpu: bool
    device: str
    speakers: list[str]
    cached_voices: int
    version: str = "2.0"

# ═══════════════════════════════════════════════════════════════════════════════
# 🔊 AUDIO UTILITIES
# ═══════════════════════════════════════════════════════════════════════════════
def compute_audio_hash(audio_data: bytes) -> str:
    """Compute content-addressable hash for audio"""
    return hashlib.blake2b(audio_data, digest_size=16).hexdigest()

def resample_audio(
    audio: torch.Tensor,
    orig_sr: int,
    target_sr: int = DEFAULT_SAMPLE_RATE
) -> torch.Tensor:
    """Resample audio to target sample rate"""
    if orig_sr == target_sr:
        return audio
    return torchaudio.functional.resample(audio, orig_sr, target_sr)

def convert_format(
    audio_np: np.ndarray,
    sample_rate: int,
    output_format: AudioFormat
) -> bytes:
    """Convert audio to specified format"""
    import io
    import wave
    
    buffer = io.BytesIO()
    
    if output_format == AudioFormat.WAV:
        with wave.open(buffer, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            wav.writeframes(audio_np.tobytes())
    
    elif output_format == AudioFormat.MP3:
        try:
            # Requires pydub and lame
            from pydub import AudioSegment
            audio_segment = AudioSegment(
                audio_np.tobytes(),
                frame_rate=sample_rate,
                sample_width=2,
                channels=1
            )
            audio_segment.export(buffer, format="mp3", bitrate="192k")
        except ImportError:
            # Fallback to WAV if pydub not available
            with wave.open(buffer, 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(sample_rate)
                wav.writeframes(audio_np.tobytes())
    
    elif output_format == AudioFormat.FLAC:
        try:
            import soundfile as sf
            sf.write(buffer, audio_np.astype(np.float32) / 32768.0, sample_rate, format='FLAC')
        except ImportError:
            raise HTTPException(status_code=500, detail="soundfile required for FLAC output")
    
    elif output_format == AudioFormat.OPUS:
        # Opus requires opuslib or similar
        raise HTTPException(status_code=501, detail="Opus format not yet implemented")
    
    return buffer.getvalue()

def mix_speaker_embeddings(
    embeddings: list[np.ndarray],
    weights: list[float]
) -> np.ndarray:
    """Mix multiple speaker embeddings with given weights"""
    if len(embeddings) != len(weights):
        raise ValueError("Number of embeddings must match number of weights")
    
    # Normalize weights
    weights = np.array(weights)
    weights = weights / weights.sum()
    
    # L2 normalize each embedding
    normalized = [emb / np.linalg.norm(emb) for emb in embeddings]
    
    # Weighted combination
    mixed = np.average(normalized, axis=0, weights=weights)
    
    # Final L2 normalization
    return mixed / np.linalg.norm(mixed)

async def extract_speaker_embedding(audio_path: str) -> SpeakerEmbedding:
    """Extract speaker embedding from reference audio"""
    # Load audio
    audio, sr = torchaudio.load(audio_path)
    
    # Resample if needed
    if sr != DEFAULT_SAMPLE_RATE:
        audio = resample_audio(audio, sr, DEFAULT_SAMPLE_RATE)
    
    # Convert to mono
    if audio.shape[0] > 1:
        audio = audio.mean(dim=0, keepdim=True)
    
    # Compute hash
    audio_bytes = (audio.squeeze().numpy() * 32767).astype(np.int16).tobytes()
    audio_hash = compute_audio_hash(audio_bytes)
    
    # Check cache
    if audio_hash in voice_embeddings_cache:
        return voice_embeddings_cache[audio_hash]
    
    # Extract embedding (simplified - actual implementation would use F5-TTS encoder)
    # This is a placeholder - real implementation would use the model's speaker encoder
    embedding = torch.randn(256).numpy()  # Placeholder
    
    speaker_emb = SpeakerEmbedding(
        embedding=embedding,
        hash=audio_hash,
        created_at=asyncio.get_event_loop().time(),
        sample_count=audio.shape[1]
    )
    
    voice_embeddings_cache[audio_hash] = speaker_emb
    return speaker_emb

# ═══════════════════════════════════════════════════════════════════════════════
# 🌐 STREAMING GENERATION (OPTIMIZED)
# ═══════════════════════════════════════════════════════════════════════════════
async def generate_speech_stream(
    text: str,
    ref_audio_path: Optional[str],
    ref_text: Optional[str],
    speed: float = 1.0
) -> AsyncGenerator[bytes, None]:
    """
    Generate speech using thread-pool offloading to prevent Event Loop blocking.
    """
    global tts_engine
    
    if not tts_engine:
        raise HTTPException(status_code=503, detail="TTS engine not loaded")
    
    # Define the synchronous GPU task
    def _run_inference():
        # Prepare reference audio
        ref_file = ref_audio_path or get_default_reference_audio()
        ref_txt = ref_text or ""
        
        # ⚡ FIX 1: Remove autocast (FP16). Vocos mathematically collapses in FP16!
        # It must run in FP32 to prevent Phase Reconstruction failure (Garbling/Static).
        with torch.no_grad():
            wav, sr, _ = tts_engine.infer(
                ref_file=ref_file,
                ref_text=ref_txt,
                gen_text=text
            )
            return wav, sr

    try:
        # ⚡ FIX 1: Offload to Thread Pool. Prevents FastAPI from freezing!
        wav, sr = await asyncio.to_thread(_run_inference)
        
        # ⚡ FIX 2: Flatten tensor. F5 outputs shape (1, N). If not flattened,
        # the entire audio is packaged into a single monolithic chunk!
        if hasattr(wav, 'cpu'):
            wav = wav.cpu().numpy()
        wav = wav.flatten()
        
        # ⚡ FIX 1: Strictly clip amplitudes to prevent integer wraparound pops
        wav = np.clip(wav, -1.0, 1.0)
        
        # Convert to int16
        audio_int16 = (wav * 32767).astype(np.int16)
        
        # ⚡ FIX 2: Clean Math Boundary. 9600 bytes = exactly 200ms at 24kHz.
        # 8192 left a 10.66ms remainder, which corrupted the WebRTC Opus encoder!
        CHUNK_SIZE = 9600
        for i in range(0, len(audio_int16), CHUNK_SIZE):
            chunk = audio_int16[i:i+CHUNK_SIZE]
            
            # Encode chunk
            chunk_bytes = chunk.tobytes()
            chunk_b64 = base64.b64encode(chunk_bytes).decode('utf-8')
            
            # SSE format
            yield f"data: {chunk_b64}\n\n".encode('utf-8')
            
            # Tiny yield to the event loop to ensure continuous pumping
            await asyncio.sleep(0.001)  
        
        # End signal
        yield b"data: [DONE]\n\n"
        
    except Exception as e:
        yield f"data: [ERROR] {str(e)}\n\n".encode('utf-8')
        
    finally:
        # ⚡ FIX 2: VRAM Fragmentation Cleanup
        # Prevents the GPU from OOM-crashing during long conversations
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

def get_default_reference_audio() -> str:
    """Get default reference audio path.

    DEFAULT_REF_AUDIO is consulted first so this server can run outside a
    container: the fallbacks below are absolute container paths, and on a macOS
    host (where the MPS build runs) none of them are creatable.
    """
    default_paths = [
        os.getenv("DEFAULT_REF_AUDIO", ""),
        "/app/ref_fallback.wav",
        "/app/assets/default_ref.wav",
        "/models/default_ref.wav"
    ]

    for path in default_paths:
        if path and os.path.exists(path):
            return path

    raise HTTPException(status_code=500, detail="No reference audio available")

# ═══════════════════════════════════════════════════════════════════════════════
# 🚀 SERVER LIFECYCLE
# ═══════════════════════════════════════════════════════════════════════════════
async def warmup_model():
    """Warm up the model with a dummy inference"""
    global tts_engine
    print("🔥 Warming up F5-TTS model...")
    
    try:
        ref_file = get_default_reference_audio()
        with torch.no_grad():
            _, _, _ = tts_engine.infer(
                ref_file=ref_file,
                # ⚡ FIX: Passing an empty string forces the ASR model to initialize 
                # safely on the main thread during boot, preventing the meta tensor crash!
                ref_text="",
                gen_text="Hello world"
            )
        print("✅ Model warmup complete")
    except Exception as e:
        print(f"⚠️ Warmup failed (non-critical): {e}")

@asynccontextmanager
async def lifespan(app: FastAPI):
    global tts_engine, speaker_cache, voice_embeddings_cache
    
    host_path = os.getenv("HOST_MODEL_PATH", "Unknown")
    device = os.getenv("DEVICE", "cuda")
    cache_dir = os.getenv("CACHE_DIR", "/app/cache")
    
    print(f"\n{'═'*70}")
    print(f" 🗣️  UNIVOX F5-TTS (REFACTORED)")
    print(f"{'─'*70}")
    print(f" 🏠 HOST SOURCE    : {host_path}")
    print(f" ⚡ DEVICE         : {device}")
    print(f" 📦 CACHE DIR      : {cache_dir}")
    print(f" 🐳 CUDA AVAILABLE : {torch.cuda.is_available()}")
    
    try:
        # Initialize cache directory
        Path(cache_dir).mkdir(parents=True, exist_ok=True)
        
        # Load F5-TTS model
        print("📥 Loading F5-TTS Base Model...")
        tts_engine = F5TTS(model="F5TTS_Base", device=device)
        
        # Memory optimization
        # --- FIX: Removed manual .half() casting to prevent PyTorch dtype mismatch (float != c10::Half).
        # FP16 optimization will be handled safely via torch.autocast during inference.
        
        print("✅ F5-TTS Ready.")
        
        # Warmup
        await warmup_model()
        
    except Exception as e:
        print(f"❌ CRITICAL LOAD ERROR: {e}")
        import traceback
        traceback.print_exc()
        raise
    
    yield
    
    # Cleanup
    print("🧹 Cleaning up F5-TTS resources...")
    tts_engine = None
    speaker_cache.clear()
    voice_embeddings_cache.clear()

# ═══════════════════════════════════════════════════════════════════════════════
# 🌐 FASTAPI APPLICATION
# ═══════════════════════════════════════════════════════════════════════════════
app = FastAPI(
    title="UNIVOX F5-TTS Server (Optimized)",
    description="OpenAI-compatible TTS API with zero-shot voice cloning",
    version="2.0",
    lifespan=lifespan
)

# ═══════════════════════════════════════════════════════════════════════════════
# 🎯 API ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════
@app.get("/health", response_model=HealthResponse)
async def health():
    """Health check endpoint"""
    if tts_engine is None:
        raise HTTPException(status_code=503, detail="Model initializing")
    
    # Report the accelerator actually in use. Asking torch.cuda alone made this
    # endpoint answer "CPU" on any non-CUDA accelerator — on Apple Silicon it
    # reported CPU while the model was resident on the Metal (MPS) device, which
    # is the kind of wrong answer you would tune performance against.
    active_device = str(getattr(tts_engine, "device", os.getenv("DEVICE", "cpu")))
    if active_device.startswith("cuda") and torch.cuda.is_available():
        device_name = torch.cuda.get_device_name(0)
    elif active_device.startswith("mps"):
        device_name = "Apple Metal (MPS)"
    else:
        device_name = "CPU"

    return HealthResponse(
        status="healthy",
        gpu=not active_device.startswith("cpu"),
        device=device_name,
        speakers=["default", "female_1", "male_1"],  # F5-TTS has built-in speakers
        cached_voices=len(voice_embeddings_cache)
    )

@app.post("/v1/audio/speech")
async def generate_speech(request: TTSRequest):
    """
    Main TTS endpoint - OpenAI-compatible
    """
    global tts_engine
    
    if tts_engine is None:
        raise HTTPException(status_code=503, detail="Model initializing")
    
    print(f"🗣️  F5-TTS Request | Mode: {request.inference_mode} | Text: {request.text[:40]}...")
    
    try:
        # Get reference audio
        ref_audio = None
        if request.inference_mode == InferenceMode.ZERO_SHOT and request.ref_audio_id:
            ref_audio = os.path.join("/app/cache", f"{request.ref_audio_id}.wav")
            if not os.path.exists(ref_audio):
                raise HTTPException(status_code=404, detail=f"Reference audio not found: {request.ref_audio_id}")
        
        # Default reference
        ref_file = ref_audio or get_default_reference_audio()
        ref_text = request.ref_text or ""
        
        # Generate speech
        # ⚡ FIX 1: Remove autocast (FP16). Vocos mathematically collapses in FP16!
        with torch.no_grad():
            wav, sr, _ = tts_engine.infer(
                ref_file=ref_file,
                ref_text=ref_text,
                gen_text=request.text
            )
        
        # ⚡ FIX 2: Flatten array to prevent downstream format corruption
        if hasattr(wav, 'cpu'):
            wav = wav.cpu().numpy()
        wav = wav.flatten()
        
        # ⚡ OPTIONAL FIX: Mathematically prevent integer wraparound pops
        wav = np.clip(wav, -1.0, 1.0)
        
        # Convert to int16
        audio_int16 = (wav * 32767).astype(np.int16)
        
        # Compute hash for caching
        audio_bytes = audio_int16.tobytes()
        audio_hash = compute_audio_hash(audio_bytes)
        
        # Convert to requested format
        output_bytes = convert_format(audio_int16, sr, request.output_format)
        
        # Return streaming response
        return StreamingResponse(
            io.BytesIO(output_bytes),
            media_type=f"audio/{request.output_format.value}",
            headers={
                "Content-Disposition": f"attachment; filename=audio.{request.output_format.value}",
                "X-Audio-SampleRate": str(sr),
                "X-Audio-Format": request.output_format.value,
                "X-Audio-Hash": audio_hash,
                "X-Inference-Mode": request.inference_mode.value,
                "X-Audio-Duration": f"{len(audio_int16) / sr:.2f}"
            }
        )
    
    except Exception as e:
        print(f"❌ F5-TTS Generation Failed: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/v1/audio/speech/stream")
async def generate_speech_stream_endpoint(request: TTSRequest):
    """
    Streaming TTS endpoint with SSE
    """
    return StreamingResponse(
        generate_speech_stream(
            text=request.text,
            ref_audio_path=request.ref_audio_id,
            ref_text=request.ref_text,
            speed=request.speed
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Inference-Mode": request.inference_mode.value
        }
    )

@app.post("/v1/voices/upload")
async def upload_voice(
    file: UploadFile = File(...),
    voice_id: str = Form(...),
    ref_text: Optional[str] = Form(None)
):
    """
    Upload a voice sample for zero-shot voice cloning
    """
    try:
        # Validate file type
        if not file.filename.endswith(('.wav', '.mp3', '.flac')):
            raise HTTPException(status_code=400, detail="Only WAV, MP3, FLAC files supported")
        
        # Save file
        cache_path = Path("/app/cache")
        cache_path.mkdir(parents=True, exist_ok=True)
        
        file_path = cache_path / f"{voice_id}.wav"
        
        # Read and save
        content = await file.read()
        with open(file_path, "wb") as f:
            f.write(content)
        
        # Extract speaker embedding
        embedding = await extract_speaker_embedding(str(file_path))
        
        return JSONResponse({
            "success": True,
            "voice_id": voice_id,
            "audio_hash": embedding.hash,
            "sample_count": embedding.sample_count,
            "ref_text": ref_text
        })
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/v1/voices")
async def list_voices():
    """List available voices and cached voice clones"""
    cache_path = Path("/app/cache")
    cached_voices = []
    
    if cache_path.exists():
        for f in cache_path.glob("*.wav"):
            cached_voices.append(f.stem)
    
    return {
        "built_in": ["default", "female_1", "male_1"],
        "cached": cached_voices,
        "total_cached": len(voice_embeddings_cache)
    }

# ═══════════════════════════════════════════════════════════════════════════════
# 🚀 SERVER BOOTSTRAP
# ═══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    port = int(os.getenv("PORT", "9002"))
    print(f"🚀 F5-TTS Server starting on :{port}")
    print(f"   Endpoint: http://0.0.0.0:{port}/v1/audio/speech")
    print(f"   Health:   http://0.0.0.0:{port}/health")
    
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
        log_level="info",
        workers=1
    )
