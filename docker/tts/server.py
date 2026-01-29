#!/usr/bin/env python3
"""
HF-NATIVE COSYVOICE SERVER (ModelScope-Free)
- Python 3.11 compatible
- OpenAI-compatible /v1/audio/speech endpoint
- HyperPyYAML case-mismatch fix + ModelScope immunization
- Duplex-optimized for laptop mic/speaker simultaneous use
"""
import os
import sys
import io
import torch
import torchaudio
import numpy as np
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔧 FIX 1: HyperPyYAML case-mismatch (Linux is case-sensitive)
# Package installs 'hyperpyyaml' (lowercase) but CosyVoice imports 'HyperPyYAML'
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
try:
    import hyperpyyaml
    sys.modules['HyperPyYAML'] = hyperpyyaml  # Patch BEFORE CosyVoice imports it
    import HyperPyYAML  # Verify patch works
    print("✅ HyperPyYAML import fixed via sys.modules patch", flush=True)
except Exception as e:
    print(f"❌ CRITICAL: hyperpyyaml patch failed! ({e})", file=sys.stderr, flush=True)
    import traceback
    traceback.print_exc()
    sys.exit(1)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🛡️ FIX 2: ModelScope immunization (before ANY CosyVoice imports)
# Creates fake module that satisfies hard-coded imports
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
import types

fake_modelscope = types.ModuleType("modelscope")
sys.modules["modelscope"] = fake_modelscope

for submod in ["models", "pipelines", "utils", "hub", "preprocessors"]:
    fake_sub = types.ModuleType(f"modelscope.{submod}")
    sys.modules[f"modelscope.{submod}"] = fake_sub
    setattr(fake_modelscope, submod, fake_sub)

def fake_snapshot_download(model_id, **kwargs):
    if os.path.exists(model_id) or model_id.startswith("/"):
        print(f"📁 Bypassing download: treating '{model_id}' as LOCAL path", flush=True)
        return model_id
    from huggingface_hub import snapshot_download
    return snapshot_download(repo_id=model_id, **kwargs)

fake_modelscope.snapshot_download = fake_snapshot_download
print("✅ ModelScope immunized: Fake snapshot_download active (HF-native)", flush=True)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🐒 FIX 3: Monkey patch legacy audio loader (TorchCodec crash fix)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
try:
    import cosyvoice.utils.file_utils
    cosyvoice.utils.file_utils.load_wav = lambda path, sample_rate=None: torchaudio.load(path)[0]
    print("✅ Audio loader patched: torchaudio backend active", flush=True)
except Exception as e:
    print(f"⚠️  Audio patch skipped (may be unnecessary): {e}", flush=True)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 LIFESPAN: Model initialization + AUDIT TRAIL
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
cosy = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global cosy
    
    host_path = os.getenv("HOST_MODEL_PATH", "NOT_SET")
    guest_path = os.getenv("MODEL_DIR", "/models")
    device_hint = os.getenv("DEVICE", "cuda")
    
    # Print audit trail EXACTLY as requested
    print(f"\n{'═'*70}")
    print(f" 🗣️  UNIVOX COSYVOICE AUDIT (HF-NATIVE | ModelScope-FREE)")
    print(f"{'─'*70}")
    print(f" 🌐 HOST MOUNT   : {host_path}")
    print(f" 📦 CONTAINER PATH: {guest_path}")
    print(f" ⚡ DEVICE HINT   : {device_hint}")
    print(f" 🐳 CUDA AVAILABLE: {'YES' if torch.cuda.is_available() else 'NO'}")
    print(f" 🧠 TORCH VERSION : {torch.__version__}")
    print(f" 🐍 PYTHON VERSION: {sys.version.split()[0]}")
   

    # 🔧 AUTO-FIX: Create cosyvoice.yaml symlink for CosyVoice3 compatibility
    # CosyVoice3 provides cosyvoice3.yaml but CosyVoice CLI expects cosyvoice.yaml
    if not os.path.exists(f"{guest_path}/cosyvoice.yaml") and os.path.exists(f"{guest_path}/cosyvoice3.yaml"):
        print(f"🔧 AUTO-FIX: Creating symlink cosyvoice3.yaml → cosyvoice.yaml", flush=True)
        try:
            os.symlink(f"{guest_path}/cosyvoice3.yaml", f"{guest_path}/cosyvoice.yaml")
            print("   ✅ Symlink created", flush=True)
        except Exception as e:
            print(f"   ⚠️ Symlink failed ({e}), falling back to copy...", flush=True)
            import shutil
            shutil.copy2(f"{guest_path}/cosyvoice3.yaml", f"{guest_path}/cosyvoice.yaml")
            print("   ✅ Config copied", flush=True)
    
    # Initialize CosyVoice with LOCAL path (bypasses ModelScope entirely)
    try:
        from cosyvoice.cli.cosyvoice import CosyVoice
        cosy = CosyVoice(guest_path)
        
        # Handle speaker listing typo variations
        try:
            speakers = cosy.list_available_spks()
        except AttributeError:
            speakers = cosy.list_avaliable_spks()
        
        print(f"✅ CosyVoice3 LOADED | Speakers: {speakers}")
        print(f"{'═'*70}\n", flush=True)
    except Exception as e:
        print(f"❌ FATAL: Model initialization failed\n   Path: {guest_path}\n   Error: {e}", file=sys.stderr, flush=True)
        import traceback
        traceback.print_exc()
        sys.exit(1)
    
    yield

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🌐 FASTAPI APPLICATION
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
app = FastAPI(
    title="UNIVOX CosyVoice TTS (HF-Native)",
    description="OpenAI-compatible TTS API | Zero ModelScope dependencies",
    lifespan=lifespan,
    version="3.1"
)

class TTSRequest(BaseModel):
    text: str
    speaker_id: str = "default"

@app.get("/health")
async def health():
    """Duplex-safe health check"""
    if cosy is None:
        raise HTTPException(status_code=503, detail="Model initializing")
    
    try:
        speakers = cosy.list_available_spks()
    except AttributeError:
        speakers = cosy.list_avaliable_spks()
    
    return {
        "status": "healthy",
        "gpu": torch.cuda.is_available(),
        "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU",
        "speakers": speakers,
        "python_version": sys.version.split()[0],
        "duplex_safe": True
    }

@app.post("/v1/audio/speech")
async def generate_speech(request: TTSRequest):
    """OpenAI TTS API compatible endpoint (duplex-optimized)"""
    if cosy is None:
        raise HTTPException(status_code=503, detail="Model initializing")
    
    # Resolve speaker with fallback
    try:
        available = cosy.list_available_spks()
    except AttributeError:
        available = cosy.list_avaliable_spks()
    
    spk = request.speaker_id if request.speaker_id in available else available[0]
    
    print(f"🗣️  TTS Request | Speaker: {spk} | Text: {request.text[:40]}{'...' if len(request.text)>40 else ''}", flush=True)
    
    try:
        # Generate audio (non-streaming for duplex stability)
        output = cosy.inference_sft(request.text, spk, stream=False)
        audio_tensor = next(iter(output))["tts_speech"]
        
        # Convert to duplex-optimized PCM
        audio_np = (audio_tensor.cpu().numpy() * 32767).astype(np.int16)
        
        # Add 50ms silence padding for duplex scenarios (prevents mic/speaker glitches)
        # 🔧 CRITICAL FIX: Match dimensions (audio is 2D [1, samples], padding must be 2D too)
        if os.getenv("DUPLEX_MODE", "true").lower() == "true":
            padding_samples = int(0.05 * 22050)
            # Reshape padding to 2D to match audio tensor shape [1, samples]
            padding_np = np.zeros((1, padding_samples), dtype=np.int16)
            audio_np = np.concatenate([audio_np, padding_np], axis=1)

        return StreamingResponse(
            io.BytesIO(audio_np.tobytes()),
            media_type="audio/x-pcm;bits=16;rate=22050;channels=1",
            headers={
                "X-Audio-SampleRate": "22050",
                "X-Audio-Format": "pcm_s16le",
                "X-Duplex-Optimized": "true"
            }
        )
    except Exception as e:
        print(f"❌ TTS Generation Failed: {e}", file=sys.stderr, flush=True)
        raise HTTPException(status_code=500, detail=str(e))

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🚀 SERVER BOOTSTRAP
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
if __name__ == "__main__":
    port = int(os.getenv("PORT", "9090"))
    print(f"🚀 UNIVOX CosyVoice Server starting on :{port}", flush=True)
    print(f"   Endpoint: http://0.0.0.0:{port}/v1/audio/speech", flush=True)
    print(f"   Health:   http://0.0.0.0:{port}/health", flush=True)
    print(f"   Duplex Mode: {'ENABLED (50ms padding)' if os.getenv('DUPLEX_MODE', 'true').lower() == 'true' else 'DISABLED'}\n", flush=True)
    
    import uvicorn
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
        log_level="info",
        workers=1,
        timeout_keep_alive=30
    )
