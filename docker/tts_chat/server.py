import os
import sys
import re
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
    if not chat:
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
    if not chat:
        raise HTTPException(status_code=503, detail="Model not ready")
    return {"status": "ready"}

@app.get("/health/startup")
async def startup_check():
    """Kubernetes startup probe"""
    if not chat:
        raise HTTPException(status_code=503, detail="Model initializing")
    return {"status": "started"}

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
            
            clean_text = normalize_text(text)
            start_time = time.time()
            
            try:
                # Generate audio
                wavs = chat.infer([clean_text], use_decoder=True)
                
                if not wavs or len(wavs) == 0:
                    raise Exception("Empty generation result")
                    
                wav = wavs[0]
                if isinstance(wav, (list, tuple)):
                    wav = wav[0]
                
                if isinstance(wav, torch.Tensor):
                    wav = wav.cpu().numpy()
                
                # Convert float -> int16
                audio_int16 = (wav * 32767).astype(np.int16)
                
                # Create WAV header (ChatTTS uses 22050 Hz)
                sample_rate = 22050
                wav_buffer = io.BytesIO()
                with wave.open(wav_buffer, 'wb') as wav_file:
                    wav_file.setnchannels(1)
                    wav_file.setsampwidth(2)
                    wav_file.setframerate(sample_rate)
                    wav_file.writeframes(audio_int16.tobytes())
                wav_buffer.seek(0)
                
                # Calculate metrics
                inference_time = time.time() - start_time
                audio_duration = len(audio_int16) / sample_rate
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
