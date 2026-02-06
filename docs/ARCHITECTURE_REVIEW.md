# Univox Architecture Review & Optimization Plan

## Executive Summary

This document provides a comprehensive architectural review and optimization roadmap for the Univox real-time voice AI system. The current implementation demonstrates solid foundational patterns but requires significant enhancements for production-grade scalability, security, and audio quality.

---

## 1. Current Architecture Analysis

### 1.1 System Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              UNIVOX SYSTEM                                   │
├─────────────────────────────────────────────────────────────────────────────┤
│  Host Layer (src/)                                                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌─────────────────┐ │
│  │   main.py    │  │  factory.py  │  │   utils.py   │  │ custom_services │ │
│  │  (Pipeline   │  │(LLM Factory) │  │  (Empty)     │  │  STT/TTS Svcs   │ │
│  │  Orchestrator)│  │              │  │              │  │                 │ │
│  └──────┬───────┘  └──────────────┘  └──────────────┘  └─────────────────┘ │
│         │                                                                    │
│         │ Pipecat Pipeline                                                   │
│         ▼                                                                    │
│  ┌─────────────────────────────────────────────────────────────────────────┐│
│  │  Transport → STT → Context Aggregator → LLM → Response Aggregator → TTS ││
│  └─────────────────────────────────────────────────────────────────────────┘│
│                                     │                                        │
│  Docker Layer                       │                                        │
│  ┌─────────────┐  ┌─────────────┐  ┌┴────────────┐  ┌─────────────┐         │
│  │ STT Service │  │TTS CosyVoice│  │  TTS F5-TTS │  │ TTS ChatTTS │         │
│  │   :9000     │  │   :9001     │  │   :9002     │  │   :9003     │         │
│  │  WebSocket  │  │   HTTP POST │  │   HTTP POST │  │   HTTP POST │         │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘         │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 1.2 Identified Anti-Patterns

#### 🔴 CRITICAL: Global Mutable State
- **Location**: [`docker/tts/server.py:70`](docker/tts/server.py:70) - `cosy = None`
- **Risk**: Race conditions during concurrent requests; prevents horizontal scaling
- **Impact**: Cannot run multiple workers; single point of failure

#### 🔴 CRITICAL: Synchronous I/O in Async Context
- **Location**: [`src/custom_services/tts_cosyvoice.py:92`](src/custom_services/tts_cosyvoice.py:92) - `asyncio.to_thread(self._play_via_system, ...)`
- **Risk**: Blocks event loop; subprocess calls are not truly async
- **Impact**: Latency spikes under load

#### 🔴 HIGH: No Authentication/Authorization
- **Location**: All endpoints
- **Risk**: Unauthorized voice cloning access; potential abuse
- **Impact**: Compliance violations; resource exhaustion attacks

#### 🟡 MEDIUM: File-Based Locking
- **Location**: [`src/custom_services/tts_cosyvoice.py:43`](src/custom_services/tts_cosyvoice.py:43) - `speaking.lock`
- **Risk**: Distributed system incompatibility; stale locks
- **Impact**: Deadlocks in multi-instance deployments

#### 🟡 MEDIUM: Hardcoded Configuration
- **Location**: [`src/main.py:47`](src/main.py:47) - `device_in=13`
- **Risk**: Environment-specific failures; no validation
- **Impact**: Deployment fragility

#### 🟡 MEDIUM: No Circuit Breaker Pattern
- **Location**: All service clients
- **Risk**: Cascading failures during service degradation
- **Impact**: Complete system outage from partial failure

### 1.3 Single Points of Failure

| Component | Failure Mode | Impact | Mitigation Priority |
|-----------|-------------|--------|---------------------|
| TTS Server (single instance) | Container crash | No voice synthesis | HIGH |
| STT WebSocket (single connection) | Connection drop | No transcription | HIGH |
| Model loading in lifespan | Load failure | Complete service unavailability | CRITICAL |
| File-based audio playback | Disk full / I/O error | Audio output failure | MEDIUM |
| Hardcoded sample rates | Device mismatch | Audio corruption | MEDIUM |

### 1.4 Coupling Issues

```
Current Coupling Analysis:
┌────────────────────────────────────────────────────────────┐
│ TIGHT COUPLING (High Risk)                                 │
├────────────────────────────────────────────────────────────┤
│ • tts_cosyvoice.py ↔ specific port :9001                   │
│ • stt_sensevoice.py ↔ specific ws://localhost:9000         │
│ • main.py ↔ specific device_in=13                          │
│ • server.py ↔ global cosy model instance                   │
│ • All services ↔ file-based locks                          │
└────────────────────────────────────────────────────────────┘
```

---

## 2. Proposed Architecture: Event-Driven Microservices

### 2.1 Target Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           API GATEWAY (Kong/Envoy)                          │
│                    Auth (OAuth2/OIDC) │ Rate Limiting │ mTLS                │
└─────────────────────────────────────────────────────────────────────────────┘
                                       │
           ┌───────────────────────────┼───────────────────────────┐
           │                           │                           │
           ▼                           ▼                           ▼
┌─────────────────────┐  ┌─────────────────────┐  ┌─────────────────────┐
│   Voice Gateway     │  │   Orchestrator      │  │   Model Registry    │
│   (WebSocket/SIP)   │  │   (Pipecat/LiveKit) │  │   (Model Mgmt)      │
│                     │  │                     │  │                     │
│ • Session mgmt      │  │ • Pipeline routing  │  │ • Model versioning  │
│ • Media streaming   │  │ • Backend selection │  │ • A/B testing       │
│ • Load balancing    │  │ • State management  │  │ • Canary deploys    │
└──────────┬──────────┘  └──────────┬──────────┘  └─────────────────────┘
           │                        │
           │    ┌───────────────────┴───────────────────┐
           │    │                                       │
           ▼    ▼                                       ▼
┌─────────────────────┐                      ┌─────────────────────┐
│   TTS Service Mesh  │                      │   STT Service Mesh  │
│   (Kubernetes)      │                      │   (Kubernetes)      │
├─────────────────────┤                      ├─────────────────────┤
│ ┌─────┐ ┌─────┐    │                      │ ┌─────┐ ┌─────┐    │
│ │Pod 1│ │Pod 2│ ...│                      │ │Pod 1│ │Pod 2│ ...│
│ └──┬──┘ └──┬──┘    │                      │ └──┬──┘ └──┬──┘    │
│    │       │       │                      │    │       │       │
│ ┌──┴───────┴──┐   │                      │ ┌──┴───────┴──┐   │
│ │  Model Cache │   │                      │ │  Model Cache │   │
│ │  (Redis)     │   │                      │ │  (Redis)     │   │
│ └──────────────┘   │                      │ └──────────────┘   │
└─────────────────────┘                      └─────────────────────┘
```

### 2.2 Unified Backend Abstraction Layer

```python
# src/backends/abstract.py
from abc import ABC, abstractmethod
from typing import AsyncIterator, Optional
from dataclasses import dataclass
import numpy as np

@dataclass
class VoiceConfig:
    sample_rate: int = 24000
    channels: int = 1
    dtype: str = "int16"
    
@dataclass  
class SynthesisRequest:
    text: str
    voice_id: Optional[str] = None
    reference_audio: Optional[bytes] = None
    speed: float = 1.0
    pitch: float = 0.0
    emotion: Optional[str] = None

class BaseVoiceBackend(ABC):
    """Unified abstraction for Pipecat and LiveKit backends"""
    
    @abstractmethod
    async def connect(self) -> None:
        """Establish backend connection"""
        pass
    
    @abstractmethod
    async def synthesize_stream(
        self, 
        request: SynthesisRequest
    ) -> AsyncIterator[np.ndarray]:
        """Stream audio chunks"""
        pass
    
    @abstractmethod
    async def clone_voice(
        self, 
        audio_samples: list[bytes],
        voice_name: str
    ) -> str:
        """Create voice clone, return voice_id"""
        pass
    
    @abstractmethod
    async def health_check(self) -> dict:
        """Return health status"""
        pass
```

### 2.3 Backend Factory with Environment-Driven Selection

```python
# src/backends/factory.py
import os
from typing import Type
from .abstract import BaseVoiceBackend
from .pipecat_backend import PipecatBackend
from .livekit_backend import LiveKitBackend

BACKEND_REGISTRY: dict[str, Type[BaseVoiceBackend]] = {
    "pipecat": PipecatBackend,
    "livekit": LiveKitBackend,
}

def create_backend(
    backend_type: str | None = None,
    config: dict | None = None
) -> BaseVoiceBackend:
    """
    Factory function for backend instantiation.
    
    Priority:
    1. Explicit backend_type parameter
    2. BACKEND_FRAMEWORK environment variable
    3. Default to "pipecat"
    """
    backend_name = (
        backend_type or 
        os.getenv("BACKEND_FRAMEWORK", "pipecat").lower()
    )
    
    if backend_name not in BACKEND_REGISTRY:
        raise ValueError(
            f"Unknown backend: {backend_name}. "
            f"Available: {list(BACKEND_REGISTRY.keys())}"
        )
    
    backend_class = BACKEND_REGISTRY[backend_name]
    return backend_class(config or {})
```

---

## 3. Resilience Patterns Implementation

### 3.1 Circuit Breaker Pattern

```python
# src/resilience/circuit_breaker.py
from enum import Enum, auto
from dataclasses import dataclass
from typing import Callable, Optional
import asyncio
import time

class CircuitState(Enum):
    CLOSED = auto()      # Normal operation
    OPEN = auto()        # Failing, reject requests
    HALF_OPEN = auto()   # Testing if recovered

@dataclass
class CircuitBreakerConfig:
    failure_threshold: int = 5
    recovery_timeout: float = 30.0
    half_open_max_calls: int = 3
    success_threshold: int = 2

class CircuitBreaker:
    """Circuit breaker for external service calls"""
    
    def __init__(self, name: str, config: CircuitBreakerConfig = None):
        self.name = name
        self.config = config or CircuitBreakerConfig()
        self.state = CircuitState.CLOSED
        self.failures = 0
        self.successes = 0
        self.last_failure_time: Optional[float] = None
        self._lock = asyncio.Lock()
    
    async def call(self, func: Callable, *args, **kwargs):
        async with self._lock:
            if self.state == CircuitState.OPEN:
                if self._should_attempt_reset():
                    self.state = CircuitState.HALF_OPEN
                    self.successes = 0
                else:
                    raise CircuitBreakerOpenError(f"Circuit {self.name} is OPEN")
        
        try:
            result = await func(*args, **kwargs)
            await self._on_success()
            return result
        except Exception as e:
            await self._on_failure()
            raise
    
    def _should_attempt_reset(self) -> bool:
        if self.last_failure_time is None:
            return True
        return (time.time() - self.last_failure_time) >= self.config.recovery_timeout
    
    async def _on_success(self):
        async with self._lock:
            if self.state == CircuitState.HALF_OPEN:
                self.successes += 1
                if self.successes >= self.config.success_threshold:
                    self.state = CircuitState.CLOSED
                    self.failures = 0
            else:
                self.failures = max(0, self.failures - 1)
    
    async def _on_failure(self):
        async with self._lock:
            self.failures += 1
            self.last_failure_time = time.time()
            
            if self.state == CircuitState.HALF_OPEN:
                self.state = CircuitState.OPEN
            elif self.failures >= self.config.failure_threshold:
                self.state = CircuitState.OPEN

class CircuitBreakerOpenError(Exception):
    pass
```

### 3.2 Bulkhead Pattern (Resource Isolation)

```python
# src/resilience/bulkhead.py
import asyncio
from dataclasses import dataclass
from typing import Optional

@dataclass
class BulkheadConfig:
    max_concurrent: int = 10
    max_queue: int = 100
    queue_timeout: float = 30.0

class Bulkhead:
    """Isolate resources to prevent cascade failures"""
    
    def __init__(self, name: str, config: BulkheadConfig = None):
        self.name = name
        self.config = config or BulkheadConfig()
        self.semaphore = asyncio.Semaphore(config.max_concurrent)
        self.queue_size = asyncio.Semaphore(config.max_queue)
    
    async def execute(self, coro):
        acquired = await asyncio.wait_for(
            self.queue_size.acquire(),
            timeout=self.config.queue_timeout
        )
        if not acquired:
            raise BulkheadFullError(f"Bulkhead {self.name} queue full")
        
        try:
            async with self.semaphore:
                return await coro
        finally:
            self.queue_size.release()

class BulkheadFullError(Exception):
    pass
```

### 3.3 Session Affinity for Voice Cloning

```python
# src/session/affinity.py
import hashlib
from typing import Optional
import redis.asyncio as redis

class VoiceCloneAffinity:
    """
    Ensures voice cloning requests for the same voice_id
    are routed to the same pod for embedding cache consistency.
    """
    
    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self.ttl = 3600  # 1 hour
    
    async def get_pod_for_voice(self, voice_id: str) -> Optional[str]:
        """Get assigned pod for voice clone"""
        key = f"voice:affinity:{voice_id}"
        return await self.redis.get(key)
    
    async def assign_voice_to_pod(self, voice_id: str, pod_id: str):
        """Assign voice to pod with sticky routing"""
        key = f"voice:affinity:{voice_id}"
        await self.redis.setex(key, self.ttl, pod_id)
    
    def compute_voice_hash(self, reference_audio: bytes) -> str:
        """Consistent hash for voice deduplication"""
        return hashlib.sha256(reference_audio).hexdigest()[:16]
```

---

## 4. Stateless Horizontal Scaling

### 4.1 Kubernetes Deployment Strategy

```yaml
# k8s/tts-deployment.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: tts-cosyvoice
spec:
  replicas: 3
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  selector:
    matchLabels:
      app: tts-cosyvoice
  template:
    metadata:
      labels:
        app: tts-cosyvoice
    spec:
      affinity:
        podAntiAffinity:
          preferredDuringSchedulingIgnoredDuringExecution:
            - weight: 100
              podAffinityTerm:
                labelSelector:
                  matchExpressions:
                    - key: app
                      operator: In
                      values:
                        - tts-cosyvoice
                topologyKey: kubernetes.io/hostname
      containers:
        - name: tts
          image: univox/tts-cosyvoice:latest
          ports:
            - containerPort: 9090
          resources:
            limits:
              nvidia.com/gpu: 1
              memory: "8Gi"
            requests:
              memory: "4Gi"
          env:
            - name: MODEL_DIR
              value: "/models"
            - name: REDIS_URL
              valueFrom:
                secretKeyRef:
                  name: tts-secrets
                  key: redis-url
          volumeMounts:
            - name: model-cache
              mountPath: /models
            - name: voice-clones
              mountPath: /voice-clones
          livenessProbe:
            httpGet:
              path: /health/live
              port: 9090
            initialDelaySeconds: 60
            periodSeconds: 10
          readinessProbe:
            httpGet:
              path: /health/ready
              port: 9090
            initialDelaySeconds: 30
            periodSeconds: 5
          startupProbe:
            httpGet:
              path: /health/startup
              port: 9090
            failureThreshold: 30
            periodSeconds: 10
      volumes:
        - name: model-cache
          persistentVolumeClaim:
            claimName: model-cache-pvc
        - name: voice-clones
          persistentVolumeClaim:
            claimName: voice-clones-pvc
---
apiVersion: v1
kind: Service
metadata:
  name: tts-cosyvoice
spec:
  selector:
    app: tts-cosyvoice
  ports:
    - port: 9090
      targetPort: 9090
  sessionAffinity: ClientIP
  sessionAffinityConfig:
    clientIP:
      timeoutSeconds: 3600
```

### 4.2 Model Pre-loading with Init Containers

```yaml
# k8s/model-init.yaml
initContainers:
  - name: model-downloader
    image: busybox
    command:
      - sh
      - -c
      - |
        if [ ! -f /models/.downloaded ]; then
          wget -O /models/model.tar.gz $MODEL_URL
          tar -xzf /models/model.tar.gz -C /models
          touch /models/.downloaded
        fi
    volumeMounts:
      - name: model-cache
        mountPath: /models
    resources:
      limits:
        memory: "2Gi"
```

---

## 5. Implementation Roadmap

### Phase 1: Foundation (Weeks 1-2)
- [ ] Implement unified backend abstraction layer
- [ ] Add circuit breaker and bulkhead patterns
- [ ] Create comprehensive configuration management
- [ ] Implement health check endpoints (liveness/readiness/startup)

### Phase 2: Security & Observability (Weeks 3-4)
- [ ] OAuth2/OIDC authentication
- [ ] mTLS for inter-service communication
- [ ] OpenTelemetry instrumentation
- [ ] Structured logging with correlation IDs

### Phase 3: Audio Quality (Weeks 5-6)
- [ ] Streaming inference with WebSocket/SSE
- [ ] Adaptive buffer management
- [ ] Voice activity detection integration
- [ ] Quality metrics (PESQ, MOS) collection

### Phase 4: Scaling & Resilience (Weeks 7-8)
- [ ] Kubernetes manifests
- [ ] Session affinity for voice cloning
- [ ] Redis-backed embedding cache
- [ ] Horizontal pod autoscaling

### Phase 5: Production Hardening (Weeks 9-10)
- [ ] Container security hardening
- [ ] CI/CD pipeline with security scanning
- [ ] Chaos engineering tests
- [ ] Performance benchmarking

---

## 6. Critical Design Decisions

### 6.1 Unified Backend Abstraction

**Decision**: Create abstract base class with Pipecat and LiveKit implementations

**Rationale**:
- Enables A/B testing between backends
- Simplifies migration paths
- Allows feature parity testing
- Reduces vendor lock-in

**Trade-offs**:
- Slight latency overhead from abstraction layer (~1-2ms)
- Additional code complexity
- Requires maintaining two implementations

**Rejected Alternative**: Direct integration with both frameworks
- Would create code duplication
- Harder to maintain consistency

### 6.2 Session Affinity Strategy

**Decision**: Redis-backed sticky sessions for voice cloning

**Rationale**:
- Ensures embedding cache consistency
- Compatible with Kubernetes pod disruption budgets
- Supports rolling updates without cache loss

**Trade-offs**:
- Requires Redis dependency
- Network round-trip for affinity lookup (~5ms)
- Cache invalidation complexity

**Rejected Alternative**: Shared NFS volume for embeddings
- Would create I/O bottleneck
- Slower than Redis for frequent lookups

### 6.3 Circuit Breaker Thresholds

**Decision**: 5 failures threshold, 30s recovery timeout

**Rationale**:
- Tuned for real-time audio constraints
- Fast enough recovery for user experience
- Prevents cascading failures

**Trade-offs**:
- May be too aggressive for bursty traffic
- Requires monitoring for false positives

---

## 7. Performance Targets

| Metric | Current | Target | Method |
|--------|---------|--------|--------|
| End-to-end latency | ~500ms | <200ms | Streaming inference, ONNX Runtime |
| Concurrent streams | 1 | 10+ | Model parallelism, batching |
| Voice clone time | N/A | <5s | Optimized embedding extraction |
| Availability | N/A | 99.9% | Circuit breakers, health checks |
| PESQ Score | N/A | >3.5 | Prosody smoothing, vocoder optimization |
| MOS Prediction | N/A | >4.0 | Neural quality estimation |

---

## 8. Security Checklist

- [ ] OAuth2/OIDC authentication for all endpoints
- [ ] Scope-based access control (voice cloning restricted)
- [ ] mTLS for service-to-service communication
- [ ] Encryption at rest for voice biometric data
- [ ] Seccomp profiles for containers
- [ ] AppArmor/SELinux policies
- [ ] Read-only root filesystems
- [ ] Capability dropping (no CAP_SYS_ADMIN)
- [ ] Secrets management with external vault
- [ ] Audit logging for compliance

---

## 9. Next Steps

1. **Immediate**: Review and approve architecture design
2. **Week 1**: Begin unified backend abstraction implementation
3. **Week 2**: Implement circuit breaker and bulkhead patterns
4. **Week 3**: Set up observability stack (OpenTelemetry)
5. **Week 4**: Implement authentication/authorization

---

*Document Version: 1.0*
*Last Updated: 2026-01-30*
*Author: Architecture Review Team*
