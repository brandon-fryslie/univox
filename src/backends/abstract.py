"""
Abstract Base Class for Voice Backend Implementations

Provides unified interface for Pipecat and LiveKit backends,
enabling seamless switching through environment-driven configuration.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import AsyncIterator, Optional, Callable, Any
from enum import Enum
import numpy as np


class AudioFormat(Enum):
    """Supported audio formats"""
    WAV = "wav"
    MP3 = "mp3"
    OGG_OPUS = "ogg_opus"
    FLAC = "flac"
    PCM = "pcm"


class EmotionStyle(Enum):
    """Emotion styles for voice synthesis"""
    NEUTRAL = "neutral"
    HAPPY = "happy"
    SAD = "sad"
    ANGRY = "angry"
    EXCITED = "excited"
    CALM = "calm"


@dataclass
class VoiceConfig:
    """Configuration for voice processing"""
    sample_rate: int = 24000
    channels: int = 1
    dtype: str = "int16"
    format: AudioFormat = AudioFormat.WAV
    
    # Streaming configuration
    chunk_duration_ms: int = 100  # Chunk size for streaming
    buffer_duration_ms: int = 200  # Buffer size for jitter handling
    
    # Quality settings
    target_pesq: float = 3.5
    target_mos: float = 4.0
    
    def __post_init__(self):
        if self.sample_rate not in [16000, 22050, 24000, 44100, 48000]:
            raise ValueError(f"Unsupported sample rate: {self.sample_rate}")


@dataclass
class SynthesisRequest:
    """Request for text-to-speech synthesis"""
    text: str
    voice_id: Optional[str] = None
    reference_audio: Optional[bytes] = None
    
    # Prosody control
    speed: float = 1.0  # 0.5 - 2.0
    pitch: float = 0.0  # -12 to +12 semitones
    energy: float = 1.0  # 0.5 - 2.0
    
    # Style control
    emotion: Optional[EmotionStyle] = None
    style_strength: float = 0.5  # 0.0 - 1.0
    
    # Language settings
    language: Optional[str] = None  # Auto-detect if None
    enable_code_switching: bool = True
    
    # Streaming
    stream: bool = True
    
    def __post_init__(self):
        if not self.text or len(self.text.strip()) == 0:
            raise ValueError("Text cannot be empty")
        if not 0.5 <= self.speed <= 2.0:
            raise ValueError("Speed must be between 0.5 and 2.0")
        if not -12 <= self.pitch <= 12:
            raise ValueError("Pitch must be between -12 and +12 semitones")


@dataclass
class VoiceCloneRequest:
    """Request for voice cloning"""
    voice_name: str
    audio_samples: list[bytes] = field(default_factory=list)
    
    # Quality validation
    min_duration_sec: float = 3.0
    max_duration_sec: float = 30.0
    min_snr_db: float = 10.0
    
    # Embedding settings
    normalize_embedding: bool = True
    l2_regularization: float = 0.01
    
    def __post_init__(self):
        if len(self.audio_samples) == 0:
            raise ValueError("At least one audio sample required")
        if not self.voice_name or len(self.voice_name.strip()) == 0:
            raise ValueError("Voice name cannot be empty")


@dataclass
class VoiceMixRequest:
    """Request for voice mixing/blending"""
    voice_ids: list[str]
    weights: list[float]
    mix_name: str
    
    def __post_init__(self):
        if len(self.voice_ids) != len(self.weights):
            raise ValueError("Voice IDs and weights must have same length")
        if abs(sum(self.weights) - 1.0) > 0.01:
            raise ValueError("Weights must sum to 1.0")


@dataclass
class SynthesisResult:
    """Result from synthesis operation"""
    audio_data: np.ndarray
    sample_rate: int
    duration_sec: float
    
    # Quality metrics
    pesq_score: Optional[float] = None
    mos_score: Optional[float] = None
    
    # Metadata
    voice_id: Optional[str] = None
    inference_time_ms: Optional[float] = None
    rtf: Optional[float] = None  # Real-time factor


@dataclass
class HealthStatus:
    """Health check result"""
    status: str  # "healthy", "degraded", "unhealthy"
    checks: dict[str, Any]
    latency_ms: float
    timestamp: str


class BaseVoiceBackend(ABC):
    """
    Abstract base class for voice backend implementations.
    
    Implementations must provide:
    - Connection management
    - Streaming synthesis
    - Voice cloning
    - Health monitoring
    """
    
    def __init__(self, config: dict[str, Any]):
        self.config = config
        self._connected = False
        self._voice_config = VoiceConfig()
    
    @property
    def is_connected(self) -> bool:
        return self._connected
    
    @abstractmethod
    async def connect(self) -> None:
        """
        Establish connection to backend service.
        
        Raises:
            ConnectionError: If connection fails
        """
        pass
    
    @abstractmethod
    async def disconnect(self) -> None:
        """Close backend connection gracefully"""
        pass
    
    @abstractmethod
    async def synthesize_stream(
        self,
        request: SynthesisRequest
    ) -> AsyncIterator[SynthesisResult]:
        """
        Stream synthesized audio chunks.
        
        Args:
            request: Synthesis request parameters
            
        Yields:
            SynthesisResult for each audio chunk
        """
        pass
    
    @abstractmethod
    async def synthesize_batch(
        self,
        requests: list[SynthesisRequest]
    ) -> list[SynthesisResult]:
        """
        Batch synthesis for non-real-time use cases.
        
        Args:
            requests: List of synthesis requests
            
        Returns:
            List of synthesis results
        """
        pass
    
    @abstractmethod
    async def clone_voice(
        self,
        request: VoiceCloneRequest
    ) -> str:
        """
        Create voice clone from reference audio.
        
        Args:
            request: Voice clone request
            
        Returns:
            voice_id for the cloned voice
            
        Raises:
            ValueError: If audio quality is insufficient
        """
        pass
    
    @abstractmethod
    async def delete_voice(self, voice_id: str) -> bool:
        """
        Delete a cloned voice.
        
        Args:
            voice_id: ID of voice to delete
            
        Returns:
            True if deleted, False if not found
        """
        pass
    
    @abstractmethod
    async def mix_voices(
        self,
        request: VoiceMixRequest
    ) -> str:
        """
        Mix multiple voices into a new voice.
        
        Args:
            request: Voice mix request
            
        Returns:
            voice_id for the mixed voice
        """
        pass
    
    @abstractmethod
    async def list_voices(self) -> list[dict[str, Any]]:
        """
        List available voices.
        
        Returns:
            List of voice metadata dictionaries
        """
        pass
    
    @abstractmethod
    async def health_check(self) -> HealthStatus:
        """
        Perform comprehensive health check.
        
        Returns:
            Health status with detailed checks
        """
        pass
    
    async def __aenter__(self):
        await self.connect()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.disconnect()
