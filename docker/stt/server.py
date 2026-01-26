import os
import io
import re
import numpy as np
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from funasr import AutoModel
# Reads 'DEVICE' passed by docker-compose
DEVICE = os.getenv("DEVICE", "cuda") 
print(f"🚀 Loading SenseVoice on {DEVICE}...", flush=True)

app = FastAPI()

# This will be "/models/SenseVoiceSmall" from docker-compose
MODEL_PATH = os.getenv("MODEL_DIR", "/models/SenseVoiceSmall")
DEVICE = os.getenv("DEVICE", "cpu")

print(f"🚀 Loading SenseVoice from Local Path: {MODEL_PATH}")

try:
    # FIX: Pass the PATH (MODEL_PATH), not the name ("iic/SenseVoiceSmall")
    model = AutoModel(
        model=MODEL_PATH,  # <--- Points directly to /models/SenseVoiceSmall
        device=DEVICE,
        trust_remote_code=True,
        disable_update=True,
        local_files_only=True # Extra safety to prevent downloads
    )
    print("✅ Model Loaded Successfully from local storage.")
except Exception as e:
    print(f"❌ CRITICAL LOAD ERROR: {e}")
    if os.path.exists(MODEL_PATH):
        print(f"   Files found in {MODEL_PATH}: {os.listdir(MODEL_PATH)}")
    else:
        print(f"   PATH NOT FOUND: {MODEL_PATH}")
        print("   Check your HF_HOME path in .env and docker-compose volume mapping.")
    raise e

@app.websocket("/ws/transcribe")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    print("🔌 Client connected")
    
    try:
        while True:
            audio_bytes = await websocket.receive_bytes()
            data_s16 = np.frombuffer(audio_bytes, dtype=np.int16)
            float32_data = data_s16.astype(np.float32) / 32768.0
            
            res = model.generate(
                input=float32_data, 
                cache={}, 
                language="en", 
                use_itn=True
            )
            
            raw_text = res[0]['text'] if isinstance(res, list) else str(res)
            clean_text = re.sub(r'<\|.*?\|>', '', raw_text).strip()
            
            await websocket.send_json({"text": clean_text})

    except WebSocketDisconnect:
        print("🔌 Client disconnected")
    except Exception as e:
        print(f"❌ Error: {e}")
        await websocket.close()

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9000)
