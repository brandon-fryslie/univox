import os
import sys
import io
import time
import wave
import torch
import numpy as np
import uvicorn
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional, Literal, Any
import logging

logger = logging.getLogger(__name__)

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

class HealthResponse(BaseModel):
    status: str
    gpu: bool
    device: str
    python_version: str
    version: str = "1.0"

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🏥 HEALTH CHECK ENDPOINTS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@app.get("/health", response_model=HealthResponse)
async def health():
    """Health check endpoint"""
    if not tts:
        raise HTTPException(status_code=503, detail="Model initializing")
    
    device = os.getenv("DEVICE", "cpu")
    return HealthResponse(
        status="healthy",
        gpu=torch.cuda.is_available(),
        device=torch.cuda.get_device_name(0) if torch.cuda.is_available() else device.upper(),
        python_version=sys.version.split()[0]
    )

@app.get("/health/live")
async def liveness_check():
    """Kubernetes liveness probe"""
    return {"status": "alive"}

@app.get("/health/ready")
async def readiness_check():
    """Kubernetes readiness probe"""
    if not tts:
        raise HTTPException(status_code=503, detail="Model not ready")
    return {"status": "ready"}

@app.get("/health/startup")
async def startup_check():
    """Kubernetes startup probe"""
    if not tts:
        raise HTTPException(status_code=503, detail="Model initializing")
    return {"status": "started"}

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

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔌 WEBSOCKET STREAMING ENDPOINT
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@app.websocket("/v1/audio/speech/stream")
async def websocket_speech_stream(websocket: WebSocket):
    """WebSocket endpoint for streaming TTS audio."""
    await websocket.accept()
    
    try:
        while True:
            # Receive JSON message
            data = await websocket.receive_json()
            text = data.get("text", "")
            
            if not text:
                await websocket.send_json({"error": "Empty text provided"})
                continue
            
            start_time = time.time()
            
            # Fallback reference audio
            ref_file = "/app/ref_fallback.wav"
            
            try:
                # Generate audio
                with torch.no_grad():
                    wav, sr, _ = tts.infer(
                        ref_file=ref_file,
                        ref_text="", 
                        gen_text=text
                    )
                
                audio_int16 = (wav * 32767).astype(np.int16)
                
                # Create WAV header
                wav_buffer = io.BytesIO()
                with wave.open(wav_buffer, 'wb') as wav_file:
                    wav_file.setnchannels(1)
                    wav_file.setsampwidth(2)
                    wav_file.setframerate(sr)
                    wav_file.writeframes(audio_int16.tobytes())
                wav_buffer.seek(0)
                
                # Calculate metrics
                inference_time = time.time() - start_time
                audio_duration = len(audio_int16) / sr
                rtf = inference_time / audio_duration if audio_duration > 0 else 0
                
                # Send WAV data
                await websocket.send_bytes(wav_buffer.read())
                
                # Send completion marker
                await websocket.send_json({
                    "done": True,
                    "duration_sec": round(audio_duration, 2),
                    "inference_time_sec": round(inference_time, 2),
                    "rtf": round(rtf, 2)
                })
                
            except Exception as e:
                print(f"❌ WebSocket Error: {e}")
                await websocket.close(code=1011, reason=str(e))
                return
                
    except WebSocketDisconnect:
        print("ℹ️  WebSocket client disconnected")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9090)
