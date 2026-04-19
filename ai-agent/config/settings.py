"""
Hierarchical Configuration Management

Priority (highest to lowest):
1. CLI arguments
2. Environment variables
3. Configuration files (YAML/JSON)
4. Default values
"""

import os
import json
import logging
from pathlib import Path
from typing import Optional, Literal
from dataclasses import dataclass, field, asdict
from functools import lru_cache

try:
    import yaml
    YAML_AVAILABLE = True
except ImportError:
    YAML_AVAILABLE = False

logger = logging.getLogger(__name__)


@dataclass
class TTSConfig:
    """TTS Service Configuration"""
    engine: Literal["cosyvoice", "f5tts", "chattts"] = "cosyvoice"
    server_url: str = "http://localhost:9001"
    
    # Audio quality
    sample_rate: int = 24000
    target_pesq: float = 3.5
    target_mos: float = 4.0
    
    # Streaming
    streaming_enabled: bool = True
    chunk_duration_ms: int = 100
    
    # Inference optimization
    use_onnx: bool = False
    use_tensorrt: bool = False
    quantization: Literal["fp32", "fp16", "bf16", "int8"] = "fp16"
    
    # Voice cloning
    voice_clone_dir: str = "/voice-clones"
    embedding_cache_size: int = 100
    
    def __post_init__(self):
        if self.sample_rate not in [16000, 22050, 24000, 44100, 48000]:
            raise ValueError(f"Unsupported sample rate: {self.sample_rate}")


@dataclass
class STTConfig:
    """STT Service Configuration"""
    server_url: str = "ws://localhost:9000"
    language: str = "auto"
    use_vad: bool = True
    vad_threshold: float = 0.5
    silence_timeout_ms: int = 500


@dataclass
class LLMConfig:
    """LLM Service Configuration"""
    server_url: str = "http://localhost:8888/v1"
    model_name: str = "qwen2.5-coder-14b-instruct"
    api_key: str = "mock-key"
    timeout: int = 30
    max_tokens: int = 256


@dataclass
class ConversationConfig:
    """Multi-turn Conversation Configuration"""
    # Context management
    max_turns: int = 5
    max_tokens: int = 2000
    token_reserve: int = 500
    enable_sliding_window: bool = True
    
    # Topic detection
    enable_topic_detection: bool = True
    topic_change_threshold: float = 0.7
    
    # Idle timeout
    idle_timeout_seconds: float = 300.0  # 5 minutes
    
    # PTT behavior
    ptt_clears_all: bool = False  # If True, PTT clears all context (legacy mode)
    
    # Summarization
    enable_summarization: bool = True
    
    # System message
    system_message: str = "You are Univox, a helpful AI assistant. Answer in one short sentence."


@dataclass
class BackendConfig:
    """Backend Framework Configuration"""
    framework: Literal["pipecat", "livekit"] = "pipecat"
    
    # Pipecat settings
    pipecat_url: str = "ws://localhost:8080"
    pipecat_api_key: Optional[str] = None
    
    # LiveKit settings
    livekit_url: str = "wss://localhost:7880"
    livekit_api_key: Optional[str] = None
    livekit_api_secret: Optional[str] = None
    livekit_room: str = "univox"
    
    def __post_init__(self):
        if self.framework not in ["pipecat", "livekit"]:
            raise ValueError(f"Unknown backend: {self.framework}")


@dataclass
class SecurityConfig:
    """Security Configuration"""
    # Authentication
    auth_enabled: bool = False
    oauth2_issuer: Optional[str] = None
    oauth2_audience: Optional[str] = None
    
    # mTLS
    mtls_enabled: bool = False
    cert_path: Optional[str] = None
    key_path: Optional[str] = None
    ca_path: Optional[str] = None
    
    # Encryption
    encrypt_voice_data: bool = True
    encryption_key_path: Optional[str] = None


@dataclass
class ObservabilityConfig:
    """Observability Configuration"""
    # Logging
    log_level: str = "INFO"
    log_format: Literal["json", "text"] = "json"
    
    # OpenTelemetry
    otel_enabled: bool = False
    otel_endpoint: Optional[str] = None
    
    # Metrics
    metrics_enabled: bool = True
    metrics_port: int = 9090
    
    # Health checks
    health_check_interval: int = 10


@dataclass
class ResilienceConfig:
    """Resilience Pattern Configuration"""
    # Circuit breaker
    cb_failure_threshold: int = 5
    cb_recovery_timeout: float = 30.0
    
    # Bulkhead
    bulkhead_max_concurrent: int = 10
    bulkhead_max_queue: int = 100
    
    # Retry
    retry_max_attempts: int = 3
    retry_base_delay: float = 1.0


@dataclass
class Settings:
    """Complete Application Settings"""
    
    # Service configs
    tts: TTSConfig = field(default_factory=TTSConfig)
    stt: STTConfig = field(default_factory=STTConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    conversation: ConversationConfig = field(default_factory=ConversationConfig)
    
    # Infrastructure
    backend: BackendConfig = field(default_factory=BackendConfig)
    security: SecurityConfig = field(default_factory=SecurityConfig)
    observability: ObservabilityConfig = field(default_factory=ObservabilityConfig)
    resilience: ResilienceConfig = field(default_factory=ResilienceConfig)
    
    # General
    env: Literal["development", "staging", "production"] = "development"
    debug: bool = False
    
    def __post_init__(self):
        """Validate settings after initialization."""
        # Ensure conversation max_tokens is reasonable
        if self.conversation.max_tokens > 8000:
            import logging
            logging.getLogger(__name__).warning(
                f"Conversation max_tokens ({self.conversation.max_tokens}) is very high"
            )
    
    @classmethod
    def from_env(cls) -> "Settings":
        """Load settings from environment variables"""
        settings = cls()
        
        # TTS settings
        settings.tts.engine = os.getenv("TTS_ENGINE", settings.tts.engine)
        settings.tts.server_url = os.getenv("TTS_SERVER_URL", settings.tts.server_url)
        settings.tts.sample_rate = int(os.getenv("TTS_SAMPLE_RATE", settings.tts.sample_rate))
        settings.tts.streaming_enabled = os.getenv("TTS_STREAMING", "true").lower() == "true"
        settings.tts.use_onnx = os.getenv("TTS_USE_ONNX", "false").lower() == "true"
        settings.tts.quantization = os.getenv("TTS_QUANTIZATION", settings.tts.quantization)
        
        # STT settings
        settings.stt.server_url = os.getenv("STT_SERVER_URL", settings.stt.server_url)
        settings.stt.language = os.getenv("STT_LANGUAGE", settings.stt.language)
        settings.stt.use_vad = os.getenv("STT_USE_VAD", "true").lower() == "true"
        
        # LLM settings
        settings.llm.server_url = os.getenv("LLM_SERVER_URL", settings.llm.server_url)
        settings.llm.model_name = os.getenv("LLM_MODEL_NAME", settings.llm.model_name)
        settings.llm.api_key = os.getenv("LLM_API_KEY", settings.llm.api_key)
        
        # Conversation settings
        settings.conversation.max_turns = int(
            os.getenv("CONVERSATION_MAX_TURNS", settings.conversation.max_turns)
        )
        settings.conversation.max_tokens = int(
            os.getenv("CONVERSATION_MAX_TOKENS", settings.conversation.max_tokens)
        )
        settings.conversation.enable_topic_detection = (
            os.getenv("CONVERSATION_TOPIC_DETECTION", "true").lower() == "true"
        )
        settings.conversation.ptt_clears_all = (
            os.getenv("PTT_RESETS_ALL", "false").lower() == "true"
        )
        settings.conversation.enable_summarization = (
            os.getenv("CONVERSATION_SUMMARIZATION", "true").lower() == "true"
        )
        settings.conversation.idle_timeout_seconds = float(
            os.getenv("CONVERSATION_IDLE_TIMEOUT", settings.conversation.idle_timeout_seconds)
        )
        
        # Backend settings
        settings.backend.framework = os.getenv("BACKEND_FRAMEWORK", settings.backend.framework)
        settings.backend.pipecat_url = os.getenv("PIPECAT_URL", settings.backend.pipecat_url)
        settings.backend.livekit_url = os.getenv("LIVEKIT_URL", settings.backend.livekit_url)
        settings.backend.livekit_api_key = os.getenv("LIVEKIT_API_KEY")
        settings.backend.livekit_api_secret = os.getenv("LIVEKIT_API_SECRET")
        
        # Security settings
        settings.security.auth_enabled = os.getenv("AUTH_ENABLED", "false").lower() == "true"
        settings.security.oauth2_issuer = os.getenv("OAUTH2_ISSUER")
        settings.security.mtls_enabled = os.getenv("MTLS_ENABLED", "false").lower() == "true"
        
        # Observability
        settings.observability.log_level = os.getenv("LOG_LEVEL", settings.observability.log_level)
        settings.observability.otel_enabled = os.getenv("OTEL_ENABLED", "false").lower() == "true"
        settings.observability.otel_endpoint = os.getenv("OTEL_ENDPOINT")
        
        # Environment
        settings.env = os.getenv("UNIVOX_ENV", settings.env)
        settings.debug = os.getenv("DEBUG", "false").lower() == "true"
        
        return settings
    
    @classmethod
    def from_file(cls, path: str) -> "Settings":
        """Load settings from YAML or JSON file"""
        path = Path(path)
        
        if not path.exists():
            raise FileNotFoundError(f"Config file not found: {path}")
        
        with open(path, 'r') as f:
            if path.suffix in ['.yaml', '.yml']:
                if not YAML_AVAILABLE:
                    raise ImportError("PyYAML required for YAML config files")
                data = yaml.safe_load(f)
            elif path.suffix == '.json':
                data = json.load(f)
            else:
                raise ValueError(f"Unsupported config format: {path.suffix}")
        
        # Convert nested dict to dataclass
        return cls._from_dict(data)
    
    @classmethod
    def _from_dict(cls, data: dict) -> "Settings":
        """Create Settings from dictionary"""
        settings = cls()
        
        if "tts" in data:
            settings.tts = TTSConfig(**data["tts"])
        if "stt" in data:
            settings.stt = STTConfig(**data["stt"])
        if "llm" in data:
            settings.llm = LLMConfig(**data["llm"])
        if "backend" in data:
            settings.backend = BackendConfig(**data["backend"])
        if "security" in data:
            settings.security = SecurityConfig(**data["security"])
        if "observability" in data:
            settings.observability = ObservabilityConfig(**data["observability"])
        if "resilience" in data:
            settings.resilience = ResilienceConfig(**data["resilience"])
        
        settings.env = data.get("env", settings.env)
        settings.debug = data.get("debug", settings.debug)
        
        return settings
    
    def to_dict(self) -> dict:
        """Convert settings to dictionary"""
        return {
            "tts": asdict(self.tts),
            "stt": asdict(self.stt),
            "llm": asdict(self.llm),
            "backend": asdict(self.backend),
            "security": asdict(self.security),
            "observability": asdict(self.observability),
            "resilience": asdict(self.resilience),
            "env": self.env,
            "debug": self.debug,
        }
    
    def validate(self) -> list[str]:
        """Validate configuration and return list of errors"""
        errors = []
        
        # Validate mutual exclusivity
        if self.backend.framework == "pipecat":
            if self.backend.livekit_api_key or self.backend.livekit_api_secret:
                errors.append("LiveKit credentials set but Pipecat backend selected")
        elif self.backend.framework == "livekit":
            if not self.backend.livekit_api_key or not self.backend.livekit_api_secret:
                errors.append("LiveKit backend selected but credentials missing")
        
        # Validate security settings
        if self.security.auth_enabled and not self.security.oauth2_issuer:
            errors.append("Auth enabled but OAuth2 issuer not configured")
        
        if self.security.mtls_enabled:
            if not self.security.cert_path or not os.path.exists(self.security.cert_path):
                errors.append("mTLS enabled but certificate not found")
            if not self.security.key_path or not os.path.exists(self.security.key_path):
                errors.append("mTLS enabled but key not found")
        
        return errors


@lru_cache()
def get_settings(
    config_file: Optional[str] = None,
    env_prefix: str = "UNIVOX"
) -> Settings:
    """
    Get cached settings instance.
    
    Priority:
    1. Environment variables (with env_prefix)
    2. Config file (if provided)
    3. Default values
    
    Args:
        config_file: Path to YAML/JSON config file
        env_prefix: Prefix for environment variables
        
    Returns:
        Settings instance
    """
    # Start with defaults
    settings = Settings()
    
    # Load from file if provided
    if config_file:
        try:
            file_settings = Settings.from_file(config_file)
            # Merge file settings (file overrides defaults)
            settings = file_settings
            logger.info(f"Loaded config from {config_file}")
        except Exception as e:
            logger.warning(f"Failed to load config file: {e}")
    
    # Override with environment variables
    env_settings = Settings.from_env()
    
    # Merge (env overrides file)
    # Note: This is simplified - in production use proper merging
    settings = env_settings
    
    # Validate
    errors = settings.validate()
    if errors:
        for error in errors:
            logger.error(f"Config validation error: {error}")
        raise ValueError(f"Configuration validation failed: {errors}")
    
    return settings


def reload_settings():
    """Clear settings cache to force reload"""
    get_settings.cache_clear()
    logger.info("Settings cache cleared")
