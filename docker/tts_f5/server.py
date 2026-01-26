import sys
import os
import uvicorn
import io
import numpy as np
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
DEVICE = os.getenv("DEVICE", "cuda")
print(f"🔹 Server Script Started ... Loading F5-TTS on {DEVICE}...", flush=True)

tts = None

# 1. Get Device from Docker Env
DEVICE = os.getenv("DEVICE", "cuda") # Default to cuda if not set

@asynccontextmanager
async def lifespan(app: FastAPI):
    global tts
    print(f"🔹 Importing F5-TTS Library (Target: {DEVICE})...", flush=True)
    try:
        from f5_tts.api import F5TTS
        
        print(f"🔹 Initializing F5-TTS Model on {DEVICE}...", flush=True)
        # CHANGED: Use the variable, not the hardcoded string
        tts = F5TTS(model="F5TTS_Base", device=DEVICE)
        print(f"✅ F5-TTS Ready. Device: {tts.device}", flush=True)
        
    except Exception as e:
        print(f"❌ CRITICAL LOAD ERROR: {e}", flush=True)
        sys.exit(1)
    yield
    print("🛑 Shutting down...")

app = FastAPI(title="Univox F5-TTS", lifespan=lifespan)

class TTSRequest(BaseModel):
    text: str
    speaker_id: str = "default" 

@app.post("/v1/audio/speech")
def generate_speech(request: TTSRequest):
    if not tts:
        raise HTTPException(status_code=503, detail="Model still loading")

    print(f"🗣️  F5 Generating ({DEVICE}): {request.text[:50]}...", flush=True)
    
    # Reference Audio Selection (Same as before)
    ref_file = "/app/ref_fallback.wav"
    repo_en = "/app/F5-TTS/tests/ref_audio/test_en_1_ref_short.wav"
    custom_ref = "/app/F5-TTS/data/univox_custom/ref.wav"
    
    if request.speaker_id == "univox" and os.path.exists(custom_ref):
        ref_file = custom_ref
    elif os.path.exists(repo_en):
        ref_file = repo_en
    
    if not os.path.exists(ref_file):
        # Fallback to avoid crash
        import glob
        wavs = glob.glob("/app/F5-TTS/**/*.wav", recursive=True)
        if wavs: ref_file = wavs[0]
        else: raise HTTPException(status_code=500, detail="No reference audio found")
    
    try:
        # Generate
        wav, sr, _ = tts.infer(
            ref_file=ref_file,
            ref_text="", 
            gen_text=request.text
        )
        print(f"✅ F5 Generation Complete. Streaming {len(wav)} samples...", flush=True) 

        audio_int16 = (wav * 32767).astype(np.int16)
        return StreamingResponse(
            io.BytesIO(audio_int16.tobytes()), 
            media_type="application/octet-stream"
        )
    except Exception as e:
        print(f"❌ Inference Error: {e}", flush=True)
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9090)
