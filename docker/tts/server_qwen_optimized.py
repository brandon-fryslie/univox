#!/usr/bin/env python3
"""
HF-NATIVE COSYVOICE SERVER (ModelScope-Free) with Optimizations
- Uses AutoModel (works without ModelScope)
- Chinese character speaker IDs (CosyVoice3-0.5B HF-native requirement)
- Zero-shot fallback for missing spk2info.pt
- Correct execution order: app defined BEFORE endpoints
- Optimized for performance with streaming and better error handling
"""
import os
import sys
import io
import time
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

# CosyVoice speaker IDs - English Female is default
# These match the speakers in spk2info.pt
AVAILABLE_SPEAKERS = ['英文女', '英文男', '中文女', '中文男', '日语女', '日语男', '粤语女', '韩语女']
DEFAULT_SPEAKER = '英文女'  # English Female as default

def get_zero_shot_prompt_wav() -> str:
    """Discover zero_shot_prompt.wav path (handles CosyVoice install variations)"""
    import cosyvoice  # type: ignore
    import os
    
    # Standard location after our Dockerfile fix
    asset_dir = os.path.join(os.path.dirname(cosyvoice.__file__), 'cli', 'asset')
    prompt_path = os.path.join(asset_dir, 'zero_shot_prompt.wav')
    
    if os.path.exists(prompt_path):
        return prompt_path
    
    # Fallback: search site-packages for asset directory
    import site
    for site_pkg in site.getsitepackages():
        fallback = os.path.join(site_pkg, 'cosyvoice', 'cli', 'asset', 'zero_shot_prompt.wav')
        if os.path.exists(fallback):
            return fallback
    
    raise FileNotFoundError(
        "zero_shot_prompt.wav not found. Expected at: " + prompt_path +
        "\nDid you copy assets in Dockerfile? (cp -r /tmp/cosyvoice/asset .../cosyvoice/cli/)"
    )
    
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

@app.post("/v1/audio/speech")
async def generate_speech(request: TTSRequest):
    """OpenAI TTS API compatible endpoint - CosyVoice3-0.5B optimized (cross-lingual default)"""
    if not model_manager.is_ready:
        raise HTTPException(status_code=503, detail="Model initializing")
    
    start_time = time.time()
    print(f"🗣️  TTS Request | Mode: {request.inference_mode} | Speaker: {request.speaker_id} | Text: {request.text[:40]}{'...' if len(request.text)>40 else ''}", flush=True)
    
    try:
        # Validate speaker_id
        if request.speaker_id not in AVAILABLE_SPEAKERS:
            print(f"⚠️ Unknown speaker '{request.speaker_id}', using default: {DEFAULT_SPEAKER}", flush=True)
            request.speaker_id = DEFAULT_SPEAKER
        
        # Handle inference modes
        if request.inference_mode == "sft":
            # SFT mode uses speaker_id from spk2info.pt
            output = model_manager.model.inference_sft(request.text, request.speaker_id, stream=False)
            print(f"✅ SFT mode with speaker: {request.speaker_id}", flush=True)
        
        elif request.inference_mode == "zero_shot":
            # Only use zero-shot for longer texts (≥20 chars) to avoid truncation
            if len(request.text.strip()) < 20:
                print(f"⚠️ Short text ({len(request.text.strip())} chars) - using sft mode instead", flush=True)
                output = model_manager.model.inference_sft(request.text, DEFAULT_SPEAKER, stream=False)
            else:
                prompt_text = request.prompt_text or "You are a helpful assistant.<|endofprompt|>希望你以后能够做的比我还好呦。"
                prompt_wav = request.prompt_wav or get_zero_shot_prompt_wav()
                
                # Ensure <|endofprompt|> token exists
                if "<|endofprompt|>" not in prompt_text:
                    prompt_text = f"You are a helpful assistant.<|endofprompt|>{prompt_text}"
                
                if not os.path.exists(prompt_wav):
                    raise HTTPException(status_code=400, detail=f"prompt_wav not found: {prompt_wav}")
                
                output = model_manager.model.inference_zero_shot(request.text, prompt_text, prompt_wav, stream=False)
        
        elif request.inference_mode == "cross_lingual":
            prompt_wav = request.prompt_wav or get_zero_shot_prompt_wav()
            output = model_manager.model.inference_cross_lingual(request.text, prompt_wav, stream=False)
        
        elif request.inference_mode == "instruct":
            print("⚠️ instruct mode not supported - using sft fallback with default speaker", flush=True)
            output = model_manager.model.inference_sft(request.text, DEFAULT_SPEAKER, stream=False)
        
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported inference_mode: {request.inference_mode}")
        
        # 🔑 CRITICAL FIX 3: Proper audio serialization (2D → 1D + scaling)
        # Handle empty output from model
        try:
            output_list = list(output)
            if not output_list:
                raise HTTPException(status_code=500, detail="Model returned empty output")
            audio_tensor = output_list[0]["tts_speech"]
        except (StopIteration, IndexError, KeyError) as e:
            print(f"❌ Model output error: {e}", file=sys.stderr, flush=True)
            raise HTTPException(status_code=500, detail=f"Failed to extract audio from model output: {e}")
        
        audio_np = audio_tensor.squeeze(0).cpu().numpy()  # [1, samples] → [samples]
        audio_np = (audio_np * 32767).astype(np.int16)    # float32 [-1,1] → int16
        
        # Apply prosody modifications
        # Apply speed change (time stretching)
        if request.speed != 1.0:
            # Simple resampling for speed change
            indices = np.round(np.arange(0, len(audio_np), request.speed)).astype(int)
            indices = indices[indices < len(audio_np)]
            audio_np = audio_np[indices]
        
        # Apply energy/volume
        audio_np = audio_np * request.energy
        
        # Clip to prevent overflow
        audio_np = np.clip(audio_np, -32768, 32767).astype(np.int16)
        
        # Add duplex padding (1D array)
        if os.getenv("DUPLEX_MODE", "true").lower() == "true":
            padding_samples = int(0.05 * 22050)
            padding_np = np.zeros(padding_samples, dtype=np.int16)
            audio_np = np.concatenate([audio_np, padding_np])
        
        # 🔑 CRITICAL FIX 4: Create valid WAV with RIFF header
        import wave
        wav_buffer = io.BytesIO()
        with wave.open(wav_buffer, 'wb') as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(22050)
            wav_file.writeframes(audio_np.tobytes())
        wav_buffer.seek(0)
        
        # Update metrics
        inference_time = time.time() - start_time
        model_manager.inference_count += 1
        model_manager.last_inference_time = inference_time
        
        return StreamingResponse(
            wav_buffer,
            media_type="audio/wav",
            headers={
                "Content-Disposition": "attachment; filename=audio.wav",
                "X-Audio-SampleRate": "22050",
                "X-Audio-Format": "wav",
                "X-Duplex-Optimized": "true",
                "X-Inference-Mode": request.inference_mode,
                "X-Audio-Length": f"{len(audio_np) / 22050:.2f}s",
                "X-Inference-Time": f"{inference_time:.3f}s"
            }
        )
    
    except Exception as e:
        model_manager.error_count += 1
        print(f"❌ TTS Generation Failed: {e}", file=sys.stderr, flush=True)
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔌 WEBSOCKET STREAMING ENDPOINT
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@app.websocket("/v1/audio/speech/stream")
async def websocket_speech_stream(websocket: WebSocket):
    """WebSocket endpoint for real-time TTS streaming"""
    await websocket.accept()
    
    if not model_manager.is_ready:
        await websocket.close(code=1011, reason="Model not ready")
        return
    
    try:
        while True:
            # Receive JSON message from client
            data = await websocket.receive_json()
            text = data.get("text", "")
            
            if not text:
                await websocket.send_json({"error": "Empty text provided"})
                continue
            
            print(f"🎙️  [TTS REQUEST] Generating speech for: '{text[:50]}{'...' if len(text)>50 else ''}'", flush=True)
            
            # Use cross_lingual mode for WebSocket (most robust)
            prompt_wav = get_zero_shot_prompt_wav()
            
            start_time = time.time()
            output = model_manager.model.inference_cross_lingual(text, prompt_wav, stream=False)
            inference_time = time.time() - start_time
            
            # Process audio
            audio_tensor = next(iter(output))["tts_speech"]
            audio_np = audio_tensor.squeeze(0).cpu().numpy()
            audio_np = (audio_np * 32767).astype(np.int16)
            
            # Calculate audio duration
            audio_duration_sec = len(audio_np) / 22050
            rtf = inference_time / audio_duration_sec if audio_duration_sec > 0 else 0
            
            # Add duplex padding if enabled
            if os.getenv("DUPLEX_MODE", "true").lower() == "true":
                padding_samples = int(0.05 * 22050)
                padding_np = np.zeros(padding_samples, dtype=np.int16)
                audio_np = np.concatenate([audio_np, padding_np])
            
            # Create WAV buffer first
            import wave
            wav_buffer = io.BytesIO()
            with wave.open(wav_buffer, 'wb') as wav_file:
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(22050)
                wav_file.writeframes(audio_np.tobytes())
            wav_buffer.seek(0)
            wav_data = wav_buffer.read()
            
            # Stream WAV data in chunks
            chunk_size = 4096
            for i in range(0, len(wav_data), chunk_size):
                chunk = wav_data[i:i+chunk_size]
                await websocket.send_bytes(chunk)
            
            # Send completion marker with metrics
            await websocket.send_json({
                "done": True, 
                "duration_sec": audio_duration_sec,
                "inference_time_sec": round(inference_time, 2),
                "rtf": round(rtf, 2)
            })
            
            # Update metrics
            model_manager.inference_count += 1
            model_manager.last_inference_time = inference_time
            
            print(f"✅ [TTS COMPLETE] Audio: {audio_duration_sec:.1f}s | Inference: {inference_time:.1f}s | RTF: {rtf:.2f}", flush=True)
            
    except WebSocketDisconnect:
        print("🔌 WebSocket client disconnected", flush=True)
    except Exception as e:
        model_manager.error_count += 1
        print(f"❌ WebSocket Error: {e}", file=sys.stderr, flush=True)
        await websocket.close(code=1011, reason=str(e))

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
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
        log_level="info",
        workers=workers,
        timeout_keep_alive=30
    )
