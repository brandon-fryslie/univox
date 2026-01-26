import sys
import os
import uvicorn
import io
import torch
import torchaudio
import numpy as np
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

# --- MONKEY PATCH (Fixes 'TorchCodec' crash) ---
try:
    import cosyvoice.utils.file_utils
    def _safe_load_wav(path, sample_rate):
        wav, sr = torchaudio.load(path)
        if sr != sample_rate:
            resampler = torchaudio.transforms.Resample(sr, sample_rate)
            wav = resampler(wav)
        return wav
    cosyvoice.utils.file_utils.load_wav = _safe_load_wav
except ImportError:
    pass
# -----------------------------------------------

from cosyvoice.cli.cosyvoice import CosyVoice

# 1. Setup Device
DEVICE = os.getenv("DEVICE", "cuda")
print(f"🔹 Server Script Started. Target Device: {DEVICE}", flush=True)

cosy = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global cosy
    try:
        model_dir = os.getenv("MODEL_DIR", "/models/CosyVoice-300M-SFT")
        print(f"🔹 Initializing CosyVoice from {model_dir}...", flush=True)
        
        # Load Model
        cosy = CosyVoice(model_dir)
        
        # GPU Check
        if DEVICE == "cuda" and torch.cuda.is_available():
            print("   ✅ CUDA Detected. Model using GPU.")
        else:
            print("   ⚠️ Running on CPU (Torch cannot see GPU).")

        print("✅ CosyVoice Ready.", flush=True)
    except Exception as e:
        print(f"❌ CRITICAL LOAD ERROR: {e}", flush=True)
        sys.exit(1)
    yield
    print("🛑 Shutting down...")

app = FastAPI(title="Univox CosyVoice", lifespan=lifespan)

class TTSRequest(BaseModel):
    text: str
    speaker_id: str = "default" 

@app.post("/v1/audio/speech")
def generate_speech(request: TTSRequest):
    if not cosy:
        raise HTTPException(status_code=503, detail="Model still loading")

    print(f"🗣️  Cosy Generating: {request.text[:50]}...", flush=True)
    
    try:
        # --- FIX: Handle "univox" speaker ID ---
        # The client sends "univox" for F5, but CosyVoice SFT crashes on unknown names.
        # We map it to a valid default speaker.
        spk_id = request.speaker_id
        valid_speakers = cosy.list_available_spks()
        
        if spk_id == "univox" or spk_id not in valid_speakers:
            # Fallback to English-Man if available, otherwise take the first valid one
            if "English-Man" in valid_speakers:
                spk_id = "English-Man"
            else:
                spk_id = valid_speakers[0]
            # print(f"   ⚠️ Mapped '{request.speaker_id}' -> '{spk_id}'")

        # 2. Generate
        output = cosy.inference_sft(
            request.text, 
            spk_id, # Use the valid ID
            stream=False 
        )
        
        # 3. Extract Audio
        generated_audio = None
        for item in output:
             generated_audio = item['tts_speech']
             break 
        
        if generated_audio is None:
             raise Exception("No audio generated")

        # 4. Convert to Int16
        audio_float = generated_audio.cpu().numpy()
        audio_int16 = (audio_float * 32767).astype(np.int16)
        
        return StreamingResponse(
            io.BytesIO(audio_int16.tobytes()), 
            media_type="application/octet-stream"
        )
        
    except Exception as e:
        print(f"❌ Inference Error: {e}", flush=True)
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9090)
