"""
Pipecat Backend Implementation

Implements the BaseVoiceBackend interface for Pipecat framework integration.
Provides containerized voice synthesis with gRPC/WebSocket interfaces.
"""

import asyncio
import logging
from typing import AsyncIterator, Any, Optional
import numpy as np
import aiohttp
from dataclasses import asdict

from .abstract import (
    BaseVoiceBackend, SynthesisRequest, SynthesisResult,
    VoiceCloneRequest, VoiceMixRequest, HealthStatus, VoiceConfig
)
from ..resilience.circuit_breaker import CircuitBreaker
from ..resilience.bulkhead import Bulkhead

logger = logging.getLogger(__name__)


class PipecatBackend(BaseVoiceBackend):
    """
    Pipecat framework backend implementation.
    
    Connects to containerized Pipecat services via HTTP/WebSocket
    for voice synthesis and cloning operations.
    """
    
    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.base_url = config.get("url", "http://localhost:9001")
        self.api_key = config.get("api_key")
        
        # HTTP session
        self._session: Optional[aiohttp.ClientSession] = None
        
        # Resilience patterns
        self._circuit_breaker = CircuitBreaker(
            "pipecat_tts",
            failure_threshold=5,
            recovery_timeout=30.0
        )
        self._bulkhead = Bulkhead(
            "pipecat_tts",
            max_concurrent=10,
            max_queue=50
        )
        
        # Voice config
        self._voice_config = VoiceConfig()
        
    async def connect(self) -> None:
        """Establish connection to Pipecat service"""
        if self._session is not None:
            return
            
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        
        timeout = aiohttp.ClientTimeout(total=30, connect=10)
        self._session = aiohttp.ClientSession(
            base_url=self.base_url,
            headers=headers,
            timeout=timeout
        )
        
        # Verify connection
        try:
            health = await self.health_check()
            if health.status == "unhealthy":
                raise ConnectionError("Pipecat service is unhealthy")
            self._connected = True
            logger.info(f"Connected to Pipecat backend at {self.base_url}")
        except Exception as e:
            await self.disconnect()
            raise ConnectionError(f"Failed to connect to Pipecat: {e}")
    
    async def disconnect(self) -> None:
        """Close connection gracefully"""
        if self._session:
            await self._session.close()
            self._session = None
        self._connected = False
        logger.info("Disconnected from Pipecat backend")
    
    async def synthesize_stream(
        self,
        request: SynthesisRequest
    ) -> AsyncIterator[SynthesisResult]:
        """
        Stream synthesized audio from Pipecat TTS service.
        
        Uses Server-Sent Events for streaming audio chunks.
        """
        if not self._session:
            raise RuntimeError("Not connected. Call connect() first.")
        
        payload = {
            "text": request.text,
            "voice_id": request.voice_id,
            "speed": request.speed,
            "pitch": request.pitch,
            "energy": request.energy,
            "emotion": request.emotion.value if request.emotion else None,
            "stream": True,
        }
        
        async def _do_synthesize():
            async with self._session.post(
                "/v1/audio/speech",
                json=payload,
                headers={"Accept": "text/event-stream"}
            ) as response:
                if response.status != 200:
                    error_text = await response.text()
                    raise RuntimeError(f"TTS error {response.status}: {error_text}")
                
                # Process SSE stream
                async for line in response.content:
                    line = line.decode("utf-8").strip()
                    if line.startswith("data: "):
                        data = line[6:]
                        if data == "[DONE]":
                            break
                        
                        # Parse audio chunk
                        import base64
                        import json
                        try:
                            chunk_data = json.loads(data)
                            audio_bytes = base64.b64decode(chunk_data["audio"])
                            audio_array = np.frombuffer(audio_bytes, dtype=np.int16)
                            
                            yield SynthesisResult(
                                audio_data=audio_array,
                                sample_rate=chunk_data.get("sample_rate", 24000),
                                duration_sec=len(audio_array) / chunk_data.get("sample_rate", 24000),
                                inference_time_ms=chunk_data.get("inference_time_ms"),
                                rtf=chunk_data.get("rtf")
                            )
                        except Exception as e:
                            logger.warning(f"Failed to parse audio chunk: {e}")
        
        # Apply resilience patterns
        async def _synthesize_with_resilience():
            async for result in _do_synthesize():
                yield result
        
        try:
            await self._circuit_breaker.call(
                lambda: self._bulkhead.execute(_synthesize_with_resilience())
            )
        except Exception as e:
            logger.error(f"Synthesis failed: {e}")
            raise
    
    async def synthesize_batch(
        self,
        requests: list[SynthesisRequest]
    ) -> list[SynthesisResult]:
        """Batch synthesis - processes sequentially for now"""
        results = []
        for request in requests:
            chunks = []
            async for result in self.synthesize_stream(request):
                chunks.append(result.audio_data)
            
            if chunks:
                combined_audio = np.concatenate(chunks)
                results.append(SynthesisResult(
                    audio_data=combined_audio,
                    sample_rate=chunks[0].sample_rate if chunks else 24000,
                    duration_sec=len(combined_audio) / (chunks[0].sample_rate if chunks else 24000)
                ))
        return results
    
    async def clone_voice(self, request: VoiceCloneRequest) -> str:
        """
        Create voice clone via Pipecat service.
        
        Uploads reference audio and returns voice_id.
        """
        if not self._session:
            raise RuntimeError("Not connected. Call connect() first.")
        
        import base64
        
        payload = {
            "voice_name": request.voice_name,
            "audio_samples": [
                base64.b64encode(audio).decode("utf-8")
                for audio in request.audio_samples
            ],
            "min_duration_sec": request.min_duration_sec,
            "max_duration_sec": request.max_duration_sec,
            "min_snr_db": request.min_snr_db,
            "normalize_embedding": request.normalize_embedding,
            "l2_regularization": request.l2_regularization,
        }
        
        async def _do_clone():
            async with self._session.post("/v1/voices/clone", json=payload) as response:
                if response.status != 200:
                    error_text = await response.text()
                    raise RuntimeError(f"Voice clone error {response.status}: {error_text}")
                
                result = await response.json()
                return result["voice_id"]
        
        return await self._circuit_breaker.call(_do_clone)
    
    async def delete_voice(self, voice_id: str) -> bool:
        """Delete a cloned voice"""
        if not self._session:
            raise RuntimeError("Not connected. Call connect() first.")
        
        async with self._session.delete(f"/v1/voices/{voice_id}") as response:
            return response.status == 204
    
    async def mix_voices(self, request: VoiceMixRequest) -> str:
        """Mix multiple voices into a new voice"""
        if not self._session:
            raise RuntimeError("Not connected. Call connect() first.")
        
        payload = {
            "voice_ids": request.voice_ids,
            "weights": request.weights,
            "mix_name": request.mix_name,
        }
        
        async with self._session.post("/v1/voices/mix", json=payload) as response:
            if response.status != 200:
                error_text = await response.text()
                raise RuntimeError(f"Voice mix error {response.status}: {error_text}")
            
            result = await response.json()
            return result["voice_id"]
    
    async def list_voices(self) -> list[dict[str, Any]]:
        """List available voices"""
        if not self._session:
            raise RuntimeError("Not connected. Call connect() first.")
        
        async with self._session.get("/v1/voices") as response:
            if response.status == 200:
                result = await response.json()
                return result.get("voices", [])
            return []
    
    async def health_check(self) -> HealthStatus:
        """Check Pipecat service health"""
        if not self._session:
            return HealthStatus(
                status="unhealthy",
                checks={"connected": False},
                latency_ms=0,
                timestamp=__import__('datetime').datetime.utcnow().isoformat()
            )
        
        import time
        start = time.time()
        
        try:
            async with self._session.get("/health") as response:
                latency_ms = (time.time() - start) * 1000
                
                if response.status == 200:
                    data = await response.json()
                    return HealthStatus(
                        status="healthy" if data.get("status") == "healthy" else "degraded",
                        checks={
                            "connected": True,
                            "gpu": data.get("gpu", False),
                            "device": data.get("device", "unknown"),
                        },
                        latency_ms=latency_ms,
                        timestamp=__import__('datetime').datetime.utcnow().isoformat()
                    )
                else:
                    return HealthStatus(
                        status="unhealthy",
                        checks={"connected": True, "http_status": response.status},
                        latency_ms=latency_ms,
                        timestamp=__import__('datetime').datetime.utcnow().isoformat()
                    )
        except Exception as e:
            return HealthStatus(
                status="unhealthy",
                checks={"connected": False, "error": str(e)},
                latency_ms=(time.time() - start) * 1000,
                timestamp=__import__('datetime').datetime.utcnow().isoformat()
            )
