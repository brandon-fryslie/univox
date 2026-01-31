#!/usr/bin/env python3
"""
UNIVOX STT Server - Production-Ready Speech-to-Text Service
SenseVoice-based with async/await, streaming support
"""

import os
import sys
import gc
import asyncio
import time
import json
import io
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any, AsyncGenerator, Callable
from enum import Enum
import logging
from pathlib import Path

import torch
import torchaudio
import numpy as np
from fastapi import FastAPI, File, UploadFile, WebSocket, WebSocketDisconnect, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ConfigDict

# Configure structured logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("univox-stt")

# ═══════════════════════════════════════════════════════════════════════════════
# Pydantic Models
# ═══════════════════════════════════════════════════════════════════════════════
class Language(str, Enum):
    """Supported languages for SenseVoice"""
    AUTO = "auto"
    ZH = "zh"  # Chinese
    EN = "en"  # English
    JA = "ja"  # Japanese
    KO = "ko"  # Korean
    YUE = "yue"  # Cantonese

class AudioFormat(str, Enum):
    """Supported audio formats"""
    WAV = "wav"
    MP3 = "mp3"
    FLAC = "flac"
    OGG = "ogg"
    M4A = "m4a"
    WEBM = "webm"

class TranscriptionResult(BaseModel):
    """Standard transcription result"""
    text: str = Field(..., description="Transcribed text")
    confidence: Optional[float] = Field(None, ge=0.0, le=1.0)
    language: str = Field("auto", description="Detected or specified language")
    processing_time_ms: Optional[float] = Field(None, description="Processing time in milliseconds")
    word_timestamps: Optional[List[Dict[str, Any]]] = Field(None, description="Word-level timestamps if available")
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "text": "Hello, this is a test.",
                "confidence": 0.95,
                "language": "en",
                "processing_time_ms": 245.5
            }
        }
    )

class StreamingTranscriptionResult(BaseModel):
    """Streaming transcription partial result"""
    is_final: bool = Field(..., description="Whether this is the final result")
    text: str = Field(..., description="Current transcription text")
    stability: float = Field(0.0, ge=0.0, le=1.0, description="Confidence/stability of the result")
    language: Optional[str] = Field(None, description="Detected language")
    start_time_ms: int = Field(..., description="Start time in audio milliseconds")
    end_time_ms: int = Field(..., description="End time in audio milliseconds")

class TranscriptionConfig(BaseModel):
    """Configuration for transcription requests"""
    language: Language = Field(Language.AUTO)
    model: str = Field("sensevoice", description="Model to use")
    response_format: str = Field("json", pattern="^(json|verbose_json|text|vtt|srt)$")
    timestamp_granularities: List[str] = Field(default_factory=list)
    use_vad: bool = Field(True, description="Enable Voice Activity Detection")
    hotwords: Optional[str] = Field(None, description="Hotwords to boost recognition")
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "language": "auto",
                "model": "sensevoice",
                "response_format": "json",
                "use_vad": True
            }
        }
    )

class HealthStatus(BaseModel):
    """Comprehensive health status"""
    status: str
    model_loaded: bool
    gpu_available: bool
    gpu_memory_used_gb: Optional[float] = None
    gpu_memory_total_gb: Optional[float] = None
    queue_depth: int
    uptime_seconds: float
    version: str = "3.0.0"

@dataclass
class InferenceRequest:
    """Internal request queue item"""
    audio_data: np.ndarray
    config: TranscriptionConfig
    future: asyncio.Future
    timestamp: float = field(default_factory=time.time)
    trace_context: Optional[Dict] = None

# ═══════════════════════════════════════════════════════════════════════════════
# Global State
# ═══════════════════════════════════════════════════════════════════════════════
stt_model = None
model_lock = asyncio.Lock()
request_queue: asyncio.Queue = asyncio.Queue(maxsize=100)
stats = {
    "requests_processed": 0,
    "total_audio_duration": 0.0,
    "start_time": time.time(),
    "errors": 0
}
shutdown_event = asyncio.Event()

# ═══════════════════════════════════════════════════════════════════════════════
# Model Management with Memory Mapping
# ═══════════════════════════════════════════════════════════════════════════════
class ModelManager:
    """Manages model lifecycle with memory-mapped weights"""
    
    def __init__(self):
        self.model = None
        self.model_path = None
        self.device = None
        self.vad_model = None
        self._initialized = False
        
    async def initialize(self, model_path: str, device: str):
        """Initialize models with optional memory-mapped loading"""
        self.model_path = model_path
        self.device = device
        
        try:
            from funasr import AutoModel
            
            logger.info(f"Loading SenseVoice model from {model_path}...")
            
            # Memory-mapped loading for large models
            mmap_enabled = os.getenv("MODEL_MMAP_ENABLED", "true").lower() == "true"
            
            self.model = AutoModel(
                model=model_path,
                device=device,
                vad_model=None,
                vad_kwargs={
                    "max_single_segment_time": int(os.getenv("STT_MAX_SEGMENT_MS", "30000")),
                    "min_single_segment_time": int(os.getenv("STT_MIN_SEGMENT_MS", "100"))
                },
                disable_update=True,
                use_mmap=mmap_enabled
            )
            
            # Warm up the model
            dummy_audio = np.zeros(16000, dtype=np.float32)
            _ = self.model.generate(input=dummy_audio, batch_size=1, disable_pbar=True)
            
            self._initialized = True
            logger.info("✅ Model initialized successfully")
            
        except Exception as e:
            logger.error(f"Failed to initialize model: {e}")
            raise
    
    async def transcribe(
        self,
        audio_data: np.ndarray,
        config: TranscriptionConfig,
        trace_context: Optional[Dict] = None
    ) -> TranscriptionResult:
        """Run transcription with metrics and tracing"""
        start_time = time.time()
        
        try:
            # Run inference in thread pool to avoid blocking
            loop = asyncio.get_event_loop()
            
            def _inference():
                inf_start = time.time()
                
                result = self.model.generate(
                    input=audio_data,
                    batch_size=1,
                    disable_pbar=True,
                    language=config.language.value if config.language != Language.AUTO else None,
                    hotwords=config.hotwords
                )
                
                return result
            
            result = await loop.run_in_executor(None, _inference)
            
            # Parse result
            if result and len(result) > 0:
                text = result[0].get("text", "")
                language = result[0].get("language", config.language.value)
                
                # Extract timestamps if available
                word_timestamps = None
                if "timestamp" in result[0]:
                    word_timestamps = result[0]["timestamp"]
            else:
                text = ""
                language = config.language.value
                word_timestamps = None
            
            processing_time_ms = (time.time() - start_time) * 1000
            
            return TranscriptionResult(
                text=text,
                confidence=None,  # SenseVoice doesn't provide confidence scores
                language=language,
                processing_time_ms=processing_time_ms,
                word_timestamps=word_timestamps
            )
            
        except Exception as e:
            logger.error(f"Transcription error: {e}")
            raise
    
    async def shutdown(self):
        """Graceful shutdown with memory cleanup"""
        logger.info("Shutting down model...")
        
        self._initialized = False
        
        # Clear model references
        if self.model:
            del self.model
            self.model = None
        
        # Force GPU memory cleanup
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.synchronize()
        
        gc.collect()
        logger.info("✅ Model shutdown complete")

model_manager = ModelManager()

# ═══════════════════════════════════════════════════════════════════════════════
# Audio Processing
# ═══════════════════════════════════════════════════════════════════════════════
class AudioProcessor:
    """Audio preprocessing and normalization"""
    
    SUPPORTED_RATES = [8000, 16000, 22050, 44100, 48000]
    TARGET_RATE = 16000
    MAX_DURATION_SEC = 300  # 5 minutes max
    
    @staticmethod
    def load_audio(
        file_content: bytes,
        target_rate: int = 16000
    ) -> np.ndarray:
        """Load and preprocess audio from bytes"""
        try:
            # Load with torchaudio
            audio_io = io.BytesIO(file_content)
            waveform, sample_rate = torchaudio.load(audio_io)
            
            # Convert to mono if stereo
            if waveform.shape[0] > 1:
                waveform = torch.mean(waveform, dim=0, keepdim=True)
            
            # Resample if needed
            if sample_rate != target_rate:
                resampler = torchaudio.transforms.Resample(
                    orig_freq=sample_rate,
                    new_freq=target_rate
                )
                waveform = resampler(waveform)
            
            # Convert to numpy and squeeze
            audio_np = waveform.squeeze().numpy()
            
            # Normalize to [-1, 1]
            if audio_np.dtype != np.float32:
                audio_np = audio_np.astype(np.float32) / np.iinfo(audio_np.dtype).max
            
            # Trim silence
            audio_np = AudioProcessor.trim_silence(audio_np)
            
            # Check duration
            duration_sec = len(audio_np) / target_rate
            if duration_sec > AudioProcessor.MAX_DURATION_SEC:
                raise ValueError(f"Audio too long: {duration_sec:.1f}s > {AudioProcessor.MAX_DURATION_SEC}s")
            
            return audio_np
            
        except Exception as e:
            logger.error(f"Audio loading error: {e}")
            raise ValueError(f"Failed to load audio: {e}")
    
    @staticmethod
    def trim_silence(
        audio: np.ndarray,
        threshold_db: float = -40.0
    ) -> np.ndarray:
        """Trim leading and trailing silence"""
        # Convert threshold from dB to amplitude
        threshold = 10 ** (threshold_db / 20)
        
        # Find non-silent regions
        mask = np.abs(audio) > threshold
        
        if not np.any(mask):
            return audio
        
        # Find first and last non-silent sample
        start = np.argmax(mask)
        end = len(mask) - np.argmax(mask[::-1])
        
        # Add small padding
        padding = int(0.1 * 16000)  # 100ms
        start = max(0, start - padding)
        end = min(len(audio), end + padding)
        
        return audio[start:end]
    
    @staticmethod
    def normalize_audio(audio: np.ndarray, target_db: float = -20.0) -> np.ndarray:
        """Normalize audio to target RMS level"""
        # Calculate current RMS
        rms = np.sqrt(np.mean(audio ** 2))
        
        if rms == 0:
            return audio
        
        # Calculate target RMS
        target_rms = 10 ** (target_db / 20)
        
        # Apply gain
        gain = target_rms / rms
        return np.clip(audio * gain, -1.0, 1.0)

# ═══════════════════════════════════════════════════════════════════════════════
# FastAPI Application
# ═══════════════════════════════════════════════════════════════════════════════
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan management"""
    # Startup
    logger.info("🚀 Starting UNIVOX STT Server...")
    
    model_path = os.getenv("MODEL_PATH", "/models")
    device = os.getenv("DEVICE", "cuda" if torch.cuda.is_available() else "cpu")
    
    await model_manager.initialize(model_path, device)
    
    # Start queue processor
    asyncio.create_task(queue_processor())
    
    logger.info("✅ Server ready")
    
    yield
    
    # Shutdown
    logger.info("🛑 Shutting down...")
    shutdown_event.set()
    await model_manager.shutdown()
    logger.info("👋 Goodbye")

app = FastAPI(
    title="UNIVOX STT API",
    description="Production-ready Speech-to-Text API with SenseVoice",
    version="3.0.0",
    lifespan=lifespan
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ═══════════════════════════════════════════════════════════════════════════════
# Queue Processor
# ═══════════════════════════════════════════════════════════════════════════════
async def queue_processor():
    """Background task to process queued requests"""
    while not shutdown_event.is_set():
        try:
            # Get request with timeout
            try:
                request = await asyncio.wait_for(
                    request_queue.get(),
                    timeout=1.0
                )
            except asyncio.TimeoutError:
                continue
            
            # Process request
            try:
                result = await model_manager.transcribe(
                    request.audio_data,
                    request.config,
                    request.trace_context
                )
                request.future.set_result(result)
            except Exception as e:
                request.future.set_exception(e)
            
            stats["requests_processed"] += 1
            
        except Exception as e:
            logger.error(f"Queue processor error: {e}")

# ═══════════════════════════════════════════════════════════════════════════════
# Health Endpoints
# ═══════════════════════════════════════════════════════════════════════════════
@app.get("/health", response_model=HealthStatus)
async def health_check():
    """Liveness probe - basic health check"""
    return HealthStatus(
        status="healthy" if model_manager._initialized else "initializing",
        model_loaded=model_manager._initialized,
        gpu_available=torch.cuda.is_available(),
        gpu_memory_used_gb=torch.cuda.memory_allocated() / 1e9 if torch.cuda.is_available() else None,
        gpu_memory_total_gb=torch.cuda.get_device_properties(0).total_memory / 1e9 if torch.cuda.is_available() else None,
        queue_depth=request_queue.qsize(),
        uptime_seconds=time.time() - stats["start_time"]
    )

@app.get("/ready")
async def readiness_check():
    """Readiness probe - ready to accept traffic"""
    if not model_manager._initialized:
        raise HTTPException(status_code=503, detail="Model not loaded")
    if request_queue.qsize() > 90:  # 90% capacity
        raise HTTPException(status_code=503, detail="Queue full")
    return {"status": "ready"}

@app.get("/startup")
async def startup_check():
    """Startup probe - application started"""
    return {"status": "started"}

# ═══════════════════════════════════════════════════════════════════════════════
# Transcription Endpoints
# ═══════════════════════════════════════════════════════════════════════════════
@app.post("/v1/audio/transcriptions", response_model=TranscriptionResult)
async def transcribe(
    file: UploadFile = File(...),
    model: str = "sensevoice",
    language: Optional[str] = None,
    response_format: str = "json",
    use_vad: bool = True,
    hotwords: Optional[str] = None
):
    """
    Transcribe audio file to text
    
    - **file**: Audio file to transcribe (wav, mp3, flac, ogg, m4a, webm)
    - **model**: Model to use (default: sensevoice)
    - **language**: Language code (auto, zh, en, ja, ko, yue)
    - **response_format**: Output format (json, verbose_json, text, vtt, srt)
    - **use_vad**: Enable Voice Activity Detection
    - **hotwords**: Comma-separated hotwords to boost
    """
    start_time = time.time()
    
    try:
        # Validate model loaded
        if not model_manager._initialized:
            raise HTTPException(status_code=503, detail="Model not loaded")
        
        # Read file
        content = await file.read()
        
        # Load and preprocess audio
        audio_np = AudioProcessor.load_audio(content)
        
        # Create config
        config = TranscriptionConfig(
            language=Language(language) if language else Language.AUTO,
            model=model,
            response_format=response_format,
            use_vad=use_vad,
            hotwords=hotwords
        )
        
        # Create future for async result
        future = asyncio.get_event_loop().create_future()
        
        # Create request
        request = InferenceRequest(
            audio_data=audio_np,
            config=config,
            future=future
        )
        
        # Add to queue
        try:
            request_queue.put_nowait(request)
        except asyncio.QueueFull:
            raise HTTPException(status_code=503, detail="Server busy, queue full")
        
        # Wait for result
        result = await future
        
        return result
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Transcription error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/v1/audio/transcriptions/stream")
async def transcribe_stream(
    file: UploadFile = File(...),
    chunk_length_ms: int = 5000,
    language: Optional[str] = None
):
    """
    Stream transcription results for long audio
    Returns partial results as Server-Sent Events
    """
    async def generate():
        # Load audio
        content = await file.read()
        audio_np = AudioProcessor.load_audio(content)
        
        # Split into chunks
        chunk_samples = int(chunk_length_ms * 16)  # 16kHz
        
        for i in range(0, len(audio_np), chunk_samples):
            chunk = audio_np[i:i + chunk_samples]
            
            if len(chunk) < 1600:  # Skip very short chunks
                continue
            
            # Transcribe chunk
            config = TranscriptionConfig(
                language=Language(language) if language else Language.AUTO
            )
            
            future = asyncio.get_event_loop().create_future()
            request = InferenceRequest(
                audio_data=chunk,
                config=config,
                future=future
            )
            
            await request_queue.put(request)
            result = await future
            
            # Yield result
            yield f"data: {result.json()}\n\n"
        
        yield "data: [DONE]\n\n"
    
    return StreamingResponse(
        generate(),
        media_type="text/event-stream"
    )

# ═══════════════════════════════════════════════════════════════════════════════
# WebSocket Streaming
# ═══════════════════════════════════════════════════════════════════════════════
@app.websocket("/v1/audio/transcriptions/ws")
async def websocket_transcribe(websocket: WebSocket):
    """
    WebSocket endpoint for real-time streaming transcription
    
    Client sends audio chunks as raw bytes (Int16), server returns transcriptions.
    Compatible with OpenAI's real-time API style.
    """
    await websocket.accept()
    logger.info("🔌 WebSocket client connected")
    
    if not model_manager._initialized:
        logger.error("❌ Error: Model not ready.")
        await websocket.close()
        return
    
    try:
        while not shutdown_event.is_set():
            # Receive raw audio bytes
            audio_bytes = await websocket.receive_bytes()
            
            # Convert Int16 -> Float32
            data_s16 = np.frombuffer(audio_bytes, dtype=np.int16)
            float32_data = data_s16.astype(np.float32) / 32768.0
            
            # Transcribe using the model manager
            config = TranscriptionConfig()
            future = asyncio.get_event_loop().create_future()
            request = InferenceRequest(
                audio_data=float32_data,
                config=config,
                future=future
            )
            
            await request_queue.put(request)
            result = await future
            
            # Clean text (remove special tokens like <|zh|><|NEUTRAL|><|Speech|>)
            clean_text = re.sub(r'<\|.*?\|>', '', result.text).strip()
            
            if clean_text:
                logger.info(f"🎤 Transcribed: {clean_text}")
                await websocket.send_json({
                    "text": clean_text,
                    "language": result.language,
                    "is_final": True
                })
            else:
                await websocket.send_json({
                    "text": "",
                    "language": result.language,
                    "is_final": True
                })
                    
    except WebSocketDisconnect:
        logger.info("🔌 WebSocket client disconnected")
    except Exception as e:
        logger.error(f"❌ WebSocket error: {e}")

# ═══════════════════════════════════════════════════════════════════════════════
# Batch Processing
# ═══════════════════════════════════════════════════════════════════════════════
class BatchTranscriptionRequest(BaseModel):
    """Batch transcription request"""
    files: List[str] = Field(..., description="List of file paths or URLs")
    config: TranscriptionConfig = Field(default_factory=lambda: TranscriptionConfig())

class BatchTranscriptionResult(BaseModel):
    """Batch transcription result"""
    results: List[TranscriptionResult]
    total_duration_ms: float
    files_processed: int
    errors: List[Dict[str, str]]

@app.post("/v1/audio/transcriptions/batch", response_model=BatchTranscriptionResult)
async def transcribe_batch(
    request: BatchTranscriptionRequest,
    background_tasks: BackgroundTasks
):
    """
    Process multiple audio files in batch
    
    Returns immediately with job ID, processes in background
    """
    # TODO: Implement batch processing with job queue
    raise HTTPException(status_code=501, detail="Batch processing not yet implemented")

# ═══════════════════════════════════════════════════════════════════════════════
# Main Entry Point
# ═══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    import uvicorn
    
    port = int(os.getenv("PORT", "9000"))
    host = os.getenv("HOST", "0.0.0.0")
    workers = 1  # Force single worker to avoid module import issues
    
    logger.info(f"🚀 Starting server on {host}:{port}")
    logger.info(f"   Workers: {workers}")
    logger.info(f"   Model path: {os.getenv('MODEL_PATH', '/models')}")
    logger.info(f"   Device: {os.getenv('DEVICE', 'auto')}")
    
    uvicorn.run(
        "server:app",
        host=host,
        port=port,
        workers=workers,
        log_level=os.getenv("LOG_LEVEL", "info").lower(),
        access_log=os.getenv("ACCESS_LOG", "true").lower() == "true"
    )
