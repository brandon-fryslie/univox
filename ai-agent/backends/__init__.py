"""
Univox Backend Abstraction Layer

Provides unified interface for Pipecat and LiveKit backends.
"""

from .abstract import BaseVoiceBackend, VoiceConfig, SynthesisRequest, VoiceCloneRequest
from .factory import create_backend, BACKEND_REGISTRY

__all__ = [
    "BaseVoiceBackend",
    "VoiceConfig", 
    "SynthesisRequest",
    "VoiceCloneRequest",
    "create_backend",
    "BACKEND_REGISTRY",
]
