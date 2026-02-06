# Univox Refactoring Roadmap

## Executive Summary

This document provides prioritized refactoring recommendations based on the comprehensive code review. Items are organized by priority level (P0-P2) and include specific implementation guidance.

---

## Priority Levels

| Level | Description | Timeline | Blocking Production? |
|-------|-------------|----------|---------------------|
| **P0 - Critical** | Security vulnerabilities, architectural blockers | Immediate | Yes |
| **P1 - High** | Performance bottlenecks, scalability issues | 1-2 weeks | Recommended |
| **P2 - Medium** | Maintainability, observability improvements | 2-4 weeks | No |

---

## P0 - Critical (Block Production)

### P0-1: Implement Authentication & Authorization

**Current State**: All endpoints are publicly accessible without any authentication.

**Risk**: Unauthorized access to voice cloning, resource exhaustion attacks, compliance violations.

**Implementation**:

```python
# src/security/auth.py
from fastapi import Security, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import jwt
from datetime import datetime, timedelta

security = HTTPBearer()

class AuthManager:
    def __init__(self, secret_key: str, algorithm: str = "HS256"):
        self.secret_key = secret_key
        self.algorithm = algorithm
    
    def create_token(self, user_id: str, roles: list[str], expires_hours: int = 24) -> str:
        payload = {
            "sub": user_id,
            "roles": roles,
            "iat": datetime.utcnow(),
            "exp": datetime.utcnow() + timedelta(hours=expires_hours)
        }
        return jwt.encode(payload, self.secret_key, algorithm=self.algorithm)
    
    async def verify_token(self, credentials: HTTPAuthorizationCredentials = Security(security)):
        try:
            payload = jwt.decode(
                credentials.credentials, 
                self.secret_key, 
                algorithms=[self.algorithm]
            )
            return payload
        except jwt.ExpiredSignatureError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token expired"
            )
        except jwt.InvalidTokenError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token"
            )

# Usage in endpoints
@app.post("/v1/audio/speech")
async def generate_speech(
    request: TTSRequest,
    user: dict = Depends(auth_manager.verify_token)
):
    # Check role-based access
    if "tts:generate" not in user.get("roles", []):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    # ... rest of handler
```

**Files to Modify**:
- [`docker/tts/server.py`](docker/tts/server.py) - Add auth middleware
- [`docker/stt/server.py`](docker/stt/server.py) - Add auth middleware
- [`src/custom_services/tts_cosyvoice.py`](src/custom_services/tts_cosyvoice.py) - Pass auth tokens
- [`src/custom_services/stt_sensevoice.py`](src/custom_services/stt_sensevoice.py) - Pass auth tokens

---

### P0-2: Remove Global Mutable State

**Current State**: Global `cosy = None` and `model = None` variables prevent horizontal scaling.

**Risk**: Race conditions, cannot run multiple workers, single point of failure.

**Implementation**:

```python
# BEFORE (docker/tts/server.py)
cosy = None  # Global mutable state

@app.post("/v1/audio/speech")
def generate_speech(request: TTSRequest):
    global cosy
    result = cosy.infer(...)  # Race condition risk

# AFTER (docker/tts/server_optimized.py)
class ModelManager:
    """Thread-safe model management"""
    
    def __init__(self):
        self._model = None
        self._lock = asyncio.Lock()
        self._initialized = False
    
    async def initialize(self, model_path: str):
        async with self._lock:
            if not self._initialized:
                self._model = AutoModel(model_dir=model_path)
                self._initialized = True
    
    @property
    def model(self):
        if not self._initialized:
            raise RuntimeError("Model not initialized")
        return self._model
    
    async def infer(self, *args, **kwargs):
        async with self._lock:  # Ensure thread safety
            return await asyncio.to_thread(self._model.infer, *args, **kwargs)

model_manager = ModelManager()  # Singleton, but thread-safe

@app.post("/v1/audio/speech")
async def generate_speech(request: TTSRequest):
    result = await model_manager.infer(...)  # Thread-safe access
```

**Files to Modify**:
- [`docker/tts/server.py`](docker/tts/server.py) - Use `ModelManager` class
- [`docker/stt/server.py`](docker/stt/server.py) - Use `ModelManager` class
- [`docker/tts_f5/server.py`](docker/tts_f5/server.py) - Use `ModelManager` class
- [`docker/tts_chat/server.py`](docker/tts_chat/server.py) - Use `ModelManager` class

---

### P0-3: Fix Synchronous I/O in Async Context

**Current State**: Subprocess calls and file I/O block the event loop.

**Risk**: Latency spikes, degraded performance under load.

**Implementation**:

```python
# BEFORE (src/custom_services/tts_cosyvoice.py)
async def _generate_audio(self, text: str, direction):
    # BLOCKING: This blocks the event loop!
    await asyncio.to_thread(self._play_via_system, audio_data, 24000)

def _play_via_system(self, audio_data, rate):
    # BLOCKING: File I/O and subprocess
    wav.write(filename, rate, audio_data)
    subprocess.run(["aplay", "-q", filename], check=True)

# AFTER (src/custom_services/tts_cosyvoice.py)
import aiofiles
import asyncio.subprocess

async def _play_via_system_async(self, audio_data, rate):
    """Async version of playback"""
    filename = f"tts_{uuid.uuid4().hex[:6]}.wav"
    
    try:
        # Async file write
        async with aiofiles.open(filename, 'wb') as f:
            # Convert to WAV bytes
            wav_buffer = io.BytesIO()
            wav.write(wav_buffer, rate, audio_data)
            await f.write(wav_buffer.getvalue())
        
        # Async subprocess
        proc = await asyncio.create_subprocess_exec(
            "aplay", "-q", filename,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        await proc.wait()
        
    finally:
        # Cleanup
        if os.path.exists(filename):
            os.remove(filename)

# Better: Use pure async audio library
# pip install sounddevice-async
import sounddevice_async as sd

async def play_audio_async(self, audio_data, rate):
    """Pure async audio playback"""
    await sd.play_async(audio_data, rate)
```

**Files to Modify**:
- [`src/custom_services/tts_cosyvoice.py`](src/custom_services/tts_cosyvoice.py) - `_play_via_system` method
- [`src/custom_services/stt_sensevoice.py`](src/custom_services/stt_sensevoice.py) - File operations

---

### P0-4: Implement Input Validation & Sanitization

**Current State**: No validation on text input, potential for injection attacks.

**Risk**: Command injection, prompt injection, resource exhaustion.

**Implementation**:

```python
# src/security/validation.py
import re
from pydantic import BaseModel, Field, validator
from fastapi import HTTPException

class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)
    speaker_id: str = Field(default="default", regex=r"^[a-zA-Z0-9_-]+$")
    
    @validator('text')
    def validate_text(cls, v):
        # Check for potential injection patterns
        dangerous_patterns = [
            r'<script.*?>',
            r'javascript:',
            r'on\w+\s*=',
            r'\$\{.*\}',
            r'<%.*%>',
        ]
        
        for pattern in dangerous_patterns:
            if re.search(pattern, v, re.IGNORECASE):
                raise ValueError("Potentially dangerous content detected")
        
        # Rate limiting check (per-user)
        # This would integrate with Redis or similar
        
        return v.strip()
    
    @validator('text')
    def check_resource_limits(cls, v):
        # Prevent resource exhaustion
        char_count = len(v)
        word_count = len(v.split())
        
        if char_count > 5000:
            raise ValueError("Text exceeds maximum length of 5000 characters")
        
        # Estimate processing time (rough heuristic)
        estimated_seconds = word_count * 0.5  # ~0.5s per word
        if estimated_seconds > 60:
            raise ValueError("Text would take too long to process")
        
        return v

# Middleware for request size limiting
@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    body = await request.body()
    if len(body) > 10 * 1024 * 1024:  # 10MB limit
        return JSONResponse(
            status_code=413,
            content={"detail": "Request body too large"}
        )
    return await call_next(request)
```

---

### P0-5: Implement Secrets Management

**Current State**: Hardcoded API keys and credentials in source code.

**Risk**: Credential exposure, security breaches.

**Implementation**:

```python
# BEFORE (src/main.py)
llm = OpenAILLMService(
    api_key="mock-key",  # HARDCODED - DANGEROUS!
    base_url=llm_url,
    model=llm_model,
)

# AFTER (src/config/settings.py)
from pydantic import BaseSettings, SecretStr
import os

class Settings(BaseSettings):
    # Use SecretStr to prevent accidental logging
    llm_api_key: SecretStr
    jwt_secret: SecretStr
    db_password: SecretStr
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False

# Load from environment or vault
settings = Settings()

# Usage
llm = OpenAILLMService(
    api_key=settings.llm_api_key.get_secret_value(),
    base_url=llm_url,
    model=llm_model,
)

# Integration with OCI Vault (for production)
# pip install oci
from oci.vault import VaultsClient
from oci.secrets import SecretsClient

class OCIVaultProvider:
    def __init__(self):
        self.secrets_client = SecretsClient(config={...})
    
    def get_secret(self, secret_name: str) -> str:
        response = self.secrets_client.get_secret_bundle_by_name(
            secret_name=secret_name,
            vault_id=self.vault_id
        )
        return base64.b64decode(response.data.secret_bundle_content.content).decode()
```

---

## P1 - High Priority

### P1-1: Complete Backend Abstraction Layer

**Current State**: Partial implementation with only Pipecat backend fully defined.

**Implementation**:

```python
# src/backends/livekit_backend.py
from .abstract import BaseVoiceBackend, SynthesisRequest, SynthesisResult
import livekit

class LiveKitBackend(BaseVoiceBackend):
    """LiveKit backend implementation"""
    
    def __init__(self, config: dict):
        super().__init__(config)
        self.room_name = config.get("room", "univox")
        self.api_key = config.get("api_key")
        self.api_secret = config.get("api_secret")
        self._room: Optional[livekit.Room] = None
    
    async def connect(self) -> None:
        """Connect to LiveKit room"""
        token = livekit.AccessToken(self.api_key, self.api_secret) \
            .with_identity("univox-server") \
            .with_name("Univox Voice AI") \
            .with_grants(livekit.VideoGrants(
                room_join=True,
                room=self.room_name,
            ))
        
        self._room = livekit.Room()
        await self._room.connect(
            self.config.get("url"),
            token.to_jwt()
        )
        self._connected = True
    
    async def synthesize_stream(
        self, 
        request: SynthesisRequest
    ) -> AsyncIterator[SynthesisResult]:
        """Stream audio through LiveKit"""
        # Implementation details...
        pass
```

**Files to Create**:
- [`src/backends/livekit_backend.py`](src/backends/livekit_backend.py) - LiveKit implementation
- [`src/backends/pipecat_backend.py`](src/backends/pipecat_backend.py) - Complete Pipecat implementation

---

### P1-2: Implement Connection Pooling for STT

**Current State**: New WebSocket connection for each audio chunk.

**Implementation**:

```python
# src/custom_services/stt_sensevoice.py
import aiohttp
from contextlib import asynccontextmanager

class STTConnectionPool:
    """Connection pool for STT WebSocket connections"""
    
    def __init__(self, url: str, max_size: int = 10):
        self.url = url
        self.max_size = max_size
        self._pool = asyncio.Queue(maxsize=max_size)
        self._semaphore = asyncio.Semaphore(max_size)
        self._initialized = False
    
    async def initialize(self):
        """Pre-create connections"""
        for _ in range(self.max_size):
            ws = await websockets.connect(self.url)
            await self._pool.put(ws)
        self._initialized = True
    
    @asynccontextmanager
    async def acquire(self):
        """Acquire connection from pool"""
        async with self._semaphore:
            ws = await self._pool.get()
            try:
                yield ws
            finally:
                # Check connection health
                if ws.open:
                    await self._pool.put(ws)
                else:
                    # Replace dead connection
                    new_ws = await websockets.connect(self.url)
                    await self._pool.put(new_ws)
    
    async def close(self):
        """Close all connections"""
        while not self._pool.empty():
            ws = await self._pool.get()
            await ws.close()

# Usage in STT service
class SenseVoiceSTTService(FrameProcessor):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.connection_pool = STTConnectionPool(
            "ws://localhost:9000/ws/transcribe",
            max_size=5
        )
    
    async def _send_to_docker(self, direction):
        async with self.connection_pool.acquire() as ws:
            await ws.send(self.audio_buffer)
            response = await ws.recv()
            # Process response...
```

---

### P1-3: Add Comprehensive Test Coverage

**Current State**: Only resilience tests exist.

**Test Structure**:

```
tests/
├── unit/
│   ├── test_resilience.py      # Existing
│   ├── test_circuit_breaker.py
│   ├── test_bulkhead.py
│   ├── test_retry.py
│   ├── test_config.py
│   ├── test_backends/
│   │   ├── test_abstract.py
│   │   ├── test_factory.py
│   │   └── test_pipecat_backend.py
│   └── test_custom_services/
│       ├── test_tts_cosyvoice.py
│       └── test_stt_sensevoice.py
├── integration/
│   ├── test_tts_api.py
│   ├── test_stt_api.py
│   └── test_end_to_end.py
├── e2e/
│   └── test_voice_pipeline.py
├── performance/
│   ├── test_latency.py
│   └── test_throughput.py
└── security/
    ├── test_auth.py
    └── test_input_validation.py
```

**Example Test**:

```python
# tests/unit/test_custom_services/test_tts_cosyvoice.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.custom_services.tts_cosyvoice import CosyVoiceTTSService

@pytest.fixture
def tts_service():
    return CosyVoiceTTSService(api_url="http://localhost:9001/v1/audio/speech")

@pytest.mark.asyncio
async def test_tts_service_initialization(tts_service):
    assert tts_service.api_url == "http://localhost:9001/v1/audio/speech"
    assert tts_service.session is None

@pytest.mark.asyncio
async def test_generate_audio_success(tts_service):
    mock_response = MagicMock()
    mock_response.status = 200
    mock_response.read = AsyncMock(return_value=b"fake_audio_data")
    
    mock_session = MagicMock()
    mock_session.post = AsyncMock(return_value=mock_response)
    
    tts_service.session = mock_session
    
    with patch.object(tts_service, '_play_via_system', new_callable=AsyncMock):
        await tts_service._generate_audio("Hello", None)
    
    mock_session.post.assert_called_once()

@pytest.mark.asyncio
async def test_generate_audio_timeout(tts_service):
    mock_session = MagicMock()
    mock_session.post = AsyncMock(side_effect=asyncio.TimeoutError())
    
    tts_service.session = mock_session
    
    # Should handle timeout gracefully
    await tts_service._generate_audio("Hello", None)  # Should not raise
```

---

### P1-4: Implement Distributed Locking

**Current State**: File-based locks (`speaking.lock`) don't work in distributed deployments.

**Implementation**:

```python
# src/resilience/distributed_lock.py
import redis.asyncio as redis
import uuid
from contextlib import asynccontextmanager

class DistributedLock:
    """Redis-based distributed locking"""
    
    def __init__(self, redis_client: redis.Redis, lock_key: str, timeout: int = 30):
        self.redis = redis_client
        self.lock_key = f"lock:{lock_key}"
        self.timeout = timeout
        self.token = str(uuid.uuid4())
    
    async def acquire(self) -> bool:
        """Try to acquire lock"""
        # SET key value NX EX seconds
        acquired = await self.redis.set(
            self.lock_key,
            self.token,
            nx=True,  # Only set if not exists
            ex=self.timeout
        )
        return acquired is not None
    
    async def release(self):
        """Release lock using Lua script for atomicity"""
        lua_script = """
        if redis.call("get", KEYS[1]) == ARGV[1] then
            return redis.call("del", KEYS[1])
        else
            return 0
        end
        """
        await self.redis.eval(lua_script, 1, self.lock_key, self.token)
    
    @asynccontextmanager
    async def lock(self):
        """Context manager for lock"""
        if not await self.acquire():
            raise LockAcquisitionError(f"Could not acquire lock: {self.lock_key}")
        try:
            yield
        finally:
            await self.release()

# Usage
redis_client = redis.Redis.from_url("redis://localhost:6379")

async def play_audio(audio_data):
    lock = DistributedLock(redis_client, "audio_playback", timeout=60)
    async with lock.lock():
        # Only one instance can play audio at a time
        await actually_play_audio(audio_data)
```

---

### P1-5: Add Structured Logging

**Current State**: Print statements scattered throughout code.

**Implementation**:

```python
# src/observability/logging.py
import structlog
import logging
import sys
from pythonjsonlogger import jsonlogger

# Configure standard library logging
handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(jsonlogger.JsonFormatter())

logging.basicConfig(
    level=logging.INFO,
    handlers=[handler],
)

# Configure structlog
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.processors.JSONRenderer()
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,
)

# Usage
def get_logger(name: str):
    return structlog.get_logger(name)

# In services
logger = get_logger("univox.tts")

# Structured logging
logger.info(
    "tts_request_received",
    text_length=len(text),
    speaker_id=speaker_id,
    request_id=request_id,
    user_id=user_id,
)

logger.error(
    "tts_generation_failed",
    error=str(e),
    error_type=type(e).__name__,
    text_preview=text[:50],
    request_id=request_id,
)
```

---

## P2 - Medium Priority

### P2-1: Optimize Model Loading with Caching

**Implementation**:

```python
# src/utils/model_cache.py
import functools
import hashlib
import pickle
from pathlib import Path
from typing import Any, Callable

class ModelCache:
    """Disk-based model cache with LRU eviction"""
    
    def __init__(self, cache_dir: str, max_size_gb: float = 10.0):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_size_bytes = max_size_gb * 1024 * 1024 * 1024
    
    def _get_cache_key(self, model_name: str, config: dict) -> str:
        """Generate cache key from model name and config"""
        key_data = f"{model_name}:{sorted(config.items())}"
        return hashlib.sha256(key_data.encode()).hexdigest()[:16]
    
    def _get_cache_path(self, cache_key: str) -> Path:
        return self.cache_dir / f"{cache_key}.pkl"
    
    def get(self, model_name: str, config: dict) -> Any:
        """Retrieve model from cache"""
        cache_key = self._get_cache_key(model_name, config)
        cache_path = self._get_cache_path(cache_key)
        
        if cache_path.exists():
            with open(cache_path, 'rb') as f:
                return pickle.load(f)
        return None
    
    def put(self, model_name: str, config: dict, model: Any):
        """Store model in cache"""
        cache_key = self._get_cache_key(model_name, config)
        cache_path = self._get_cache_path(cache_key)
        
        # Check cache size and evict if necessary
        self._enforce_size_limit()
        
        with open(cache_path, 'wb') as f:
            pickle.dump(model, f)
    
    def _enforce_size_limit(self):
        """Remove oldest files if cache exceeds max size"""
        files = sorted(
            self.cache_dir.glob("*.pkl"),
            key=lambda f: f.stat().st_mtime
        )
        
        total_size = sum(f.stat().st_size for f in files)
        
        while total_size > self.max_size_bytes and files:
            oldest = files.pop(0)
            total_size -= oldest.stat().st_size
            oldest.unlink()
```

---

### P2-2: Implement A/B Testing for Models

```python
# src/experimentation/ab_testing.py
import random
from dataclasses import dataclass
from typing import Dict, List
from datetime import datetime

@dataclass
class Experiment:
    name: str
    variants: List[str]
    weights: List[float]
    
class ABTestManager:
    """Manage A/B tests for voice models"""
    
    def __init__(self):
        self.experiments: Dict[str, Experiment] = {}
        self.assignments: Dict[str, str] = {}
    
    def register_experiment(self, experiment: Experiment):
        """Register a new experiment"""
        self.experiments[experiment.name] = experiment
    
    def get_variant(self, user_id: str, experiment_name: str) -> str:
        """Get variant assignment for user"""
        assignment_key = f"{user_id}:{experiment_name}"
        
        if assignment_key in self.assignments:
            return self.assignments[assignment_key]
        
        experiment = self.experiments[experiment_name]
        variant = random.choices(
            experiment.variants,
            weights=experiment.weights
        )[0]
        
        self.assignments[assignment_key] = variant
        return variant
    
    def track_outcome(self, user_id: str, experiment_name: str, metric: str, value: float):
        """Track experiment outcome"""
        # Send to analytics/metrics system
        pass

# Usage
ab_manager = ABTestManager()
ab_manager.register_experiment(Experiment(
    name="tts_model_v2",
    variants=["cosyvoice", "f5tts"],
    weights=[0.5, 0.5]
))

variant = ab_manager.get_variant(user_id, "tts_model_v2")
if variant == "f5tts":
    tts_url = "http://localhost:9002"
else:
    tts_url = "http://localhost:9001"
```

---

### P2-3: Add Voice Quality Metrics

```python
# src/quality/metrics.py
import numpy as np
from pesq import pesq
from pystoi import stoi

class VoiceQualityMetrics:
    """Calculate voice quality metrics"""
    
    @staticmethod
    def calculate_pesq(
        reference: np.ndarray,
        degraded: np.ndarray,
        sample_rate: int = 16000
    ) -> float:
        """Calculate PESQ score"""
        return pesq(sample_rate, reference, degraded, 'wb')
    
    @staticmethod
    def calculate_stoi(
        reference: np.ndarray,
        degraded: np.ndarray,
        sample_rate: int = 16000
    ) -> float:
        """Calculate STOI (Short-Time Objective Intelligibility)"""
        return stoi(reference, degraded, sample_rate, extended=False)
    
    @staticmethod
    def calculate_mos(predicted_pesq: float) -> float:
        """Estimate MOS from PESQ"""
        # Rough mapping from PESQ to MOS
        return min(5.0, max(1.0, predicted_pesq * 0.8 + 1.5))
    
    @staticmethod
    def calculate_snr(audio: np.ndarray) -> float:
        """Calculate Signal-to-Noise Ratio"""
        signal_power = np.mean(audio ** 2)
        noise_power = np.mean((audio - np.mean(audio)) ** 2)
        return 10 * np.log10(signal_power / noise_power) if noise_power > 0 else float('inf')

# Integration in TTS service
async def generate_with_quality_check(text: str) -> bytes:
    audio = await generate_audio(text)
    
    # Calculate quality metrics
    metrics = {
        "snr_db": VoiceQualityMetrics.calculate_snr(audio),
        "duration_sec": len(audio) / sample_rate,
    }
    
    # Log metrics
    logger.info("tts_quality_metrics", **metrics)
    
    # Alert if quality is poor
    if metrics["snr_db"] < 10:
        logger.warning("poor_audio_quality", snr_db=metrics["snr_db"])
    
    return audio
```

---

## Implementation Timeline

```mermaid
gantt
    title Univox Refactoring Timeline
    dateFormat  YYYY-MM-DD
    section P0 - Critical
    Authentication & AuthZ      :p0-1, 2026-02-01, 3d
    Remove Global State         :p0-2, after p0-1, 3d
    Fix Async I/O               :p0-3, after p0-2, 2d
    Input Validation            :p0-4, after p0-3, 2d
    Secrets Management          :p0-5, after p0-4, 2d
    
    section P1 - High
    Backend Abstraction         :p1-1, after p0-5, 5d
    Connection Pooling          :p1-2, after p1-1, 3d
    Test Coverage               :p1-3, after p1-2, 7d
    Distributed Locking         :p1-4, after p1-3, 3d
    Structured Logging          :p1-5, after p1-4, 3d
    
    section P2 - Medium
    Model Caching               :p2-1, after p1-5, 5d
    A/B Testing                 :p2-2, after p2-1, 3d
    Quality Metrics             :p2-3, after p2-2, 3d
```

---

## Success Metrics

| Metric | Current | P0 Target | P1 Target | P2 Target |
|--------|---------|-----------|-----------|-----------|
| Test Coverage | 5% | 60% | 80% | 85% |
| Security Score | D | B | A | A+ |
| P99 Latency | 2000ms | 1000ms | 500ms | 300ms |
| Concurrent Users | 1 | 10 | 50 | 100 |
| Uptime | N/A | 99.5% | 99.9% | 99.99% |

---

*Document Version: 1.0*  
*Last Updated: 2026-01-31*