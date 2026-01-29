import os
import sys
import re
import io
import torch
import numpy as np
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

# CRITICAL IMPORT
import ChatTTS

chat = None

def normalize_text(text: str) -> str:
    """Aggressive cleaning to prevent 'narrow() length must be non-negative' crash."""
    if not text: return ""
    # Expand basic contractions
    text = text.replace("'t", " not").replace("'s", " is")
    # Remove complex punctuation that trips the tokenizer
    text = re.sub(r"[^a-zA-Z0-9\s\.,]", "", text)
    # Ensure it ends with a period
    text = text.strip()
    if text and text[-1] not in ".,":
        text += "."
    return "[uv_break] " + text 

@asynccontextmanager
async def lifespan(app: FastAPI):
    global chat
    
    host_path = os.getenv("HOST_MODEL_PATH", "Unknown")
    guest_path = os.getenv("MODEL_DIR", "/models")
    device = os.getenv("DEVICE", "cpu")

    print(f"\n{'═'*70}\n 🗣️  UNIVOX CHATTTS AUDIT\n{'─'*70}")
    print(f" 🏠 HOST SOURCE : {host_path}")
    print(f" 📦 GUEST PATH   : {guest_path}")
    print(f" ⚡ DEVICE       : {device}")

    try:
        chat = ChatTTS.Chat()
        print(f"📥 Loading ChatTTS from {guest_path}...")
        
        # FIX: use 'custom_path' instead of 'local_path' for newer versions
        chat.load(
            source="local", 
            custom_path=guest_path, 
            device=device,
            compile=False # Disable compile to save startup time/errors
        )
        print("✅ ChatTTS Ready.")
    except Exception as e:
        print(f"❌ CRITICAL LOAD ERROR: {e}")

    yield

app = FastAPI(lifespan=lifespan)

class TTSRequest(BaseModel):
    text: str
    speaker_id: str = "default"

@app.post("/v1/audio/speech")
def generate_speech(request: TTSRequest):
    if not chat:
        raise HTTPException(status_code=503, detail="Model loading")

    clean_text = normalize_text(request.text)
    print(f"🗣️  ChatTTS Generating: {clean_text[:30]}...")

    try:
        # Infer
        wavs = chat.infer([clean_text], use_decoder=True)
        
        if not wavs or len(wavs) == 0:
            raise Exception("Empty generation result")
            
        # ChatTTS often returns a list of lists/tensors
        wav = wavs[0]
        if isinstance(wav, (list, tuple)):
            wav = wav[0]
        
        # Convert if it's a tensor
        if isinstance(wav, torch.Tensor):
            wav = wav.cpu().numpy()
            
        # Convert float -> int16
        audio_int16 = (wav * 32767).astype(np.int16)
        return StreamingResponse(
            io.BytesIO(audio_int16.tobytes()), 
            media_type="application/octet-stream"
        )
    except Exception as e:
        print(f"❌ Error: {e}")
        # Return silence on error to prevent Client crashes
        return HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9090)
