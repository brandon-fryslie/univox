import os
import sys
import io
import torch
import numpy as np
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

# CRITICAL IMPORT
from f5_tts.api import F5TTS

tts = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global tts
    
    host_path = os.getenv("HOST_MODEL_PATH", "Unknown")
    device = os.getenv("DEVICE", "cuda")
    
    print(f"\n{'═'*70}\n 🗣️  UNIVOX F5-TTS AUDIT\n{'─'*70}")
    print(f" 🏠 HOST SOURCE : {host_path}")
    print(f" ⚡ DEVICE       : {device}")
    
    try:
        # F5TTS loads from its internal cache structure or HOST_F5_MODELS in the .env
        # It doesn't strictly take a 'model_dir' arg in the constructor for the base model
        print("📥 Initializing F5-TTS Base...")
        tts = F5TTS(model="F5TTS_Base", device=device)
        
        # MEMORY OPTIMIZATION
        if device == "cuda":
            print("⚡ Converting to FP16 (Half Precision) to save VRAM...")
            try:
                if hasattr(tts, 'model'): tts.model = tts.model.half()
                if hasattr(tts, 'ema_model') and tts.ema_model: tts.ema_model = tts.ema_model.half()
            except Exception as e:
                print(f"⚠️ FP16 Conversion warning: {e}")

        print("✅ F5-TTS Ready.")
    except Exception as e:
        print(f"❌ CRITICAL LOAD ERROR: {e}")

    yield

app = FastAPI(lifespan=lifespan)

class TTSRequest(BaseModel):
    text: str
    speaker_id: str = "default"

@app.post("/v1/audio/speech")
def generate_speech(request: TTSRequest):
    if not tts:
        raise HTTPException(status_code=503, detail="Model loading")

    print(f"🗣️  F5 Generating: {request.text[:30]}...")
    
    # Fallback reference audio
    ref_file = "/app/ref_fallback.wav"
    if not os.path.exists(ref_file):
        # Create a dummy silent wav if missing, or use a bundled one
        # For now, we assume one exists or F5 will use internal default
        pass

    try:
        # Generate with no_grad for memory safety
        with torch.no_grad():
            wav, sr, _ = tts.infer(
                ref_file=ref_file,
                ref_text="", 
                gen_text=request.text
            )
        
        audio_int16 = (wav * 32767).astype(np.int16)
        return StreamingResponse(
            io.BytesIO(audio_int16.tobytes()), 
            media_type="application/octet-stream"
        )
    except Exception as e:
        print(f"❌ Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9090)
