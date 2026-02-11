import os
import sys
import re
import torch
import numpy as np
import uvicorn
from dotenv import load_dotenv
load_dotenv()  # ← reads .env file and puts it into os environment
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from funasr import AutoModel

# --- GLOBAL VARIABLES ---
model = None

host_port = int(os.getenv("STT_LOCAL_SERVER_PORT", "9090"))
print(f" ⚡ HOST PORT       : {host_port}")

# --- LIFESPAN (STARTUP & SHUTDOWN) ---
@asynccontextmanager
async def lifespan(app: FastAPI):
    global model
    
    # 1. READ CONFIG
    host_path = os.getenv("HOST_MODEL_PATH", "Unknown")
    guest_path = os.getenv("MODEL_DIR", "/models")
    device = os.getenv("DEVICE", "cpu")

    # 2. AUDIT LOG
    print(f"\n{'═'*70}\n 🚀 UNIVOX STT (SENSEVOICE) AUDIT\n{'─'*70}")
    print(f" 🏠 HOST SOURCE : {host_path}")
    print(f" 📦 GUEST PATH   : {guest_path}")
    print(f" ⚡ DEVICE       : {device}")
    
    if torch.cuda.is_available():
        print(f" 🛠️  GPU HARDWARE : {torch.cuda.get_device_name(0)}")
    else:
        print(f" 🐌 GPU HARDWARE : None (Using CPU)")
    print(f"{'═'*70}\n")

    # 3. PATH FIX FOR FUNASR (Crucial!)
    # FunASR needs the model directory in sys.path to find 'model.py'
    if guest_path not in sys.path:
        sys.path.append(guest_path)

    # 4. LOAD MODEL
    try:
        print(f"📥 Loading SenseVoice from {guest_path}...")
        model = AutoModel(
            model=guest_path,
            device=device,
            trust_remote_code=True,
            disable_update=True,
            local_files_only=True,
        )
        print("✅ SenseVoice Loaded Successfully.")
    except Exception as e:
        print(f"❌ CRITICAL LOAD ERROR: {e}")
        # Keep server alive to show logs, but model remains None
        
    yield
    print("🛑 Shutting down STT Service...")

app = FastAPI(lifespan=lifespan)

# --- WEBSOCKET ENDPOINT ---
@app.websocket("/ws/transcribe")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    print("🔌 Client connected")
    
    if model is None:
        print("❌ Error: Model not ready.")
        await websocket.close()
        return

    try:
        while True:
            audio_bytes = await websocket.receive_bytes()
            
            # Convert Int16 -> Float32
            data_s16 = np.frombuffer(audio_bytes, dtype=np.int16)
            float32_data = data_s16.astype(np.float32) / 32768.0
            
            # Inference
            res = model.generate(
                input=float32_data, 
                cache={}, 
                language="en", 
                use_itn=True
            )
            
            # Clean Text
            raw = res[0]['text'] if isinstance(res, list) and len(res) > 0 else ""
            clean = re.sub(r'<\|.*?\|>', '', raw).strip()
            
            if clean:
                await websocket.send_json({"text": clean})

    except WebSocketDisconnect:
        print("🔌 Client disconnected")
    except Exception as e:
        print(f"❌ WebSocket Error: {e}")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=host_port)
