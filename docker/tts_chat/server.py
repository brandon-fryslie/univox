import uvicorn
import io
import re
import os
import numpy as np
import ChatTTS
import torch
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from num2words import num2words 

app = FastAPI(title="Univox ChatTTS")

# 1. Get Device
DEVICE = os.getenv("DEVICE", "cuda")
print(f"🚀 Loading ChatTTS on {DEVICE}...", flush=True)

chat = ChatTTS.Chat()
# CHANGED: Dynamic device loading
chat.load(compile=False, device=DEVICE)
print("✅ ChatTTS Loaded.")

class TTSRequest(BaseModel):
    text: str
    seed: int = 2222 

def normalize_text(text: str) -> str:
    if not text: return ""
    try:
        text = re.sub(r"(\d+)", lambda x: num2words(int(x.group(0))), text)
    except: pass
    text = re.sub(r"[^a-zA-Z\s\.\,\?\!\']", "", text)
    return text.strip()

@app.post("/v1/audio/speech")
async def generate_speech(request: TTSRequest):
    clean_text = normalize_text(request.text)
    if not clean_text or len(clean_text) < 4:
        return StreamingResponse(io.BytesIO(b'\x00' * 16000), media_type="application/octet-stream")

    print(f"🗣️  Generating: {clean_text[:50]}")
    torch.manual_seed(request.seed)
    
    # --- DYNAMIC PARAMETERS ---
    if DEVICE == 'cpu':
        # Safe/Boring mode for CPU to prevent crashes
        temp = 0.0001
        top_k = 1
    else:
        # Expressive mode for GPU
        temp = 0.3
        top_k = 20

    params_refine = ChatTTS.Chat.RefineTextParams(
        prompt='[oral_2][laugh_0][break_6]',
        temperature=temp, top_P=0.7, top_K=top_k
    )
    params_infer = ChatTTS.Chat.InferCodeParams(
        prompt="[speed_5]",
        temperature=temp, top_P=0.7, top_K=top_k,
    )

    try:
        wavs = chat.infer(
            [clean_text], 
            use_decoder=True,
            params_refine_text=params_refine,
            params_infer_code=params_infer,
            do_text_normalization=False,
        )
        
        audio_float = wavs[0] 
        audio_int16 = (np.array(audio_float) * 32767).astype(np.int16)
        
        return StreamingResponse(
            io.BytesIO(audio_int16.tobytes()), 
            media_type="application/octet-stream"
        )
        
    except RuntimeError as e:
        if "narrow" in str(e) or "non-negative" in str(e):
            print(f"⚠️ CPU/Math Error: {e}. Returning silence.")
            return StreamingResponse(io.BytesIO(b'\x00' * 16000), media_type="application/octet-stream")
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        print(f"❌ Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9090)
