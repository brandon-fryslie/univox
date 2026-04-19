"""
Backend Factory for Voice Service Implementations

Provides factory function to instantiate Pipecat or LiveKit backends
based on environment configuration.
"""

import os
import logging
from typing import Type, Optional
from .abstract import BaseVoiceBackend

# Lazy imports to avoid loading unnecessary dependencies
_pipecat_backend: Optional[Type[BaseVoiceBackend]] = None
_livekit_backend: Optional[Type[BaseVoiceBackend]] = None

logger = logging.getLogger(__name__)


def _get_pipecat_backend() -> Type[BaseVoiceBackend]:
    """Lazy load Pipecat backend to avoid import errors when not used"""
    global _pipecat_backend
    if _pipecat_backend is None:
        from .pipecat_backend import PipecatBackend
        _pipecat_backend = PipecatBackend
    return _pipecat_backend


def _get_livekit_backend() -> Type[BaseVoiceBackend]:
    """Lazy load LiveKit backend to avoid import errors when not used"""
    global _livekit_backend
    if _livekit_backend is None:
        from .livekit_backend import LiveKitBackend
        _livekit_backend = LiveKitBackend
    return _livekit_backend


# Registry of available backends
BACKEND_REGISTRY: dict[str, callable] = {
    "pipecat": _get_pipecat_backend,
    "livekit": _get_livekit_backend,
}


def create_backend(
    backend_type: Optional[str] = None,
    config: Optional[dict] = None
) -> BaseVoiceBackend:
    """
    Factory function for backend instantiation.
    
    Priority order for backend selection:
    1. Explicit backend_type parameter
    2. BACKEND_FRAMEWORK environment variable
    3. Default to "pipecat"
    
    Args:
        backend_type: Explicit backend type ("pipecat" or "livekit")
        config: Configuration dictionary for the backend
        
    Returns:
        Instantiated backend implementation
        
    Raises:
        ValueError: If backend_type is unknown
        RuntimeError: If backend instantiation fails
        
    Example:
        >>> backend = create_backend("pipecat", {"url": "ws://localhost:8080"})
        >>> async with backend:
        ...     result = await backend.synthesize_stream(request)
    """
    # Determine backend type
    backend_name = (
        backend_type or 
        os.getenv("BACKEND_FRAMEWORK", "pipecat").lower()
    )
    
    logger.info(f"Creating backend: {backend_name}")
    
    # Validate backend name
    if backend_name not in BACKEND_REGISTRY:
        available = ", ".join(BACKEND_REGISTRY.keys())
        raise ValueError(
            f"Unknown backend: '{backend_name}'. "
            f"Available backends: {available}"
        )
    
    # Get backend class (lazy loading)
    try:
        backend_class = BACKEND_REGISTRY[backend_name]()
    except ImportError as e:
        raise RuntimeError(
            f"Failed to import {backend_name} backend dependencies. "
            f"Ensure required packages are installed: {e}"
        )
    
    # Instantiate with configuration
    config = config or {}
    
    # Merge with environment variables
    env_config = {
        "pipecat": {
            "url": os.getenv("PIPECAT_URL", "ws://localhost:8080"),
            "api_key": os.getenv("PIPECAT_API_KEY"),
        },
        "livekit": {
            "url": os.getenv("LIVEKIT_URL", "wss://localhost:7880"),
            "api_key": os.getenv("LIVEKIT_API_KEY"),
            "api_secret": os.getenv("LIVEKIT_API_SECRET"),
            "room": os.getenv("LIVEKIT_ROOM", "univox"),
        }
    }
    
    if backend_name in env_config:
        config = {**env_config[backend_name], **config}
    
    try:
        instance = backend_class(config)
        logger.info(f"Successfully created {backend_name} backend")
        return instance
    except Exception as e:
        raise RuntimeError(
            f"Failed to instantiate {backend_name} backend: {e}"
        )


def list_backends() -> list[str]:
    """Return list of available backend names"""
    return list(BACKEND_REGISTRY.keys())


def get_backend_info(backend_type: Optional[str] = None) -> dict:
    """
    Get information about a backend or all backends.
    
    Args:
        backend_type: Specific backend to query, or None for all
        
    Returns:
        Dictionary with backend information
    """
    if backend_type:
        if backend_type not in BACKEND_REGISTRY:
            raise ValueError(f"Unknown backend: {backend_type}")
        backends = [backend_type]
    else:
        backends = list(BACKEND_REGISTRY.keys())
    
    info = {}
    for name in backends:
        env_vars = {
            "pipecat": ["PIPECAT_URL", "PIPECAT_API_KEY"],
            "livekit": ["LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "LIVEKIT_ROOM"],
        }
        
        info[name] = {
            "available": True,
            "environment_variables": env_vars.get(name, []),
            "current_config": {
                var: os.getenv(var, "<not set>") 
                for var in env_vars.get(name, [])
            }
        }
    
    return info
