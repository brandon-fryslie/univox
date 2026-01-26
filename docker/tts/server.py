import os
import sys
import torch
import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

# Ensure imports work inside the container
sys.path.append("/app/CosyVoice")
sys.path.append("/app/CosyVoice/third_party/Matcha-TTS")

try:
    from cosyvoice.cli.cosyvoice import CosyVoice
    from cosyvoice.utils.file_utils import load_wav
except ImportError as e:
    print(f"❌ IMPORT ERROR: {e}")
    sys.exit(1)

app = FastAPI(title="Univox TTS Service")

MODEL_DIR = os.getenv("MODEL_DIR", "/models/CosyVoice-300M-SFT")
print(f"🚀 Loading CosyVoice from: {MODEL_DIR}")

try:
    tts_model = CosyVoice(MODEL_DIR)
    print("✅ CosyVoice Model Loaded Successfully.")
except Exception as e:
    print(f"❌ CRITICAL LOAD ERROR: {e}")
    sys.exit(1)

class TTSRequest(BaseModel):
    text: str
    speaker_id: str = "auto" # Default is now 'auto'

@app.post("/v1/audio/speech")
async def generate_speech(request: TTSRequest):
    print(f"🗣️  Generating: {request.text[:50]}...")
    
    target_spk = request.speaker_id
    
    # --- FIX: Robust Speaker Selection ---
    if target_spk == "auto":
        try:
            # 1. Get list of actual speakers in the model
            available_spks = tts_model.list_avaliable_spks()
            
            # 2. Try to find an English one
            found_english = False
            for spk in available_spks:
                if "En" in spk or "en" in spk:
                    target_spk = spk
                    found_english = True
                    break
            
            # 3. Fallback: If no English, use the FIRST one found
            if not found_english and len(available_spks) > 0:
                target_spk = available_spks[0]
                print(f"⚠️ No English voice found. Fallback to: {target_spk}")
                
        except Exception as e:
            print(f"⚠️ Speaker detection failed: {e}")
            target_spk = "中文女" # Absolute hard fallback

    print(f"🎤 Using Speaker ID: {target_spk}")

    def audio_stream_generator():
        try:
            for result in tts_model.inference_sft(request.text, target_spk):
                if 'tts_speech' in result:
                    audio_tensor = result['tts_speech']
                    audio_data = audio_tensor.numpy().flatten()
                    audio_int16 = (audio_data * 32767).astype(np.int16)
                    yield audio_int16.tobytes()
        except Exception as e:
            print(f"❌ Generation Error: {e}")

    return StreamingResponse(
        audio_stream_generator(), 
        media_type="application/octet-stream"
    )

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9001)
