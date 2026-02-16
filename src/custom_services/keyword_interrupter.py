"""
Keyword Barge-In Processor Module
==================================

A custom Pipecat FrameProcessor that uses OpenWakeWord to detect specific
keywords (e.g., 'Stop', 'Wait', 'Hold on') and trigger immediate interruption
of TTS playback for low-latency barge-in functionality.

Features:
    - Local keyword detection using OpenWakeWord (no cloud latency)
    - Configurable detection threshold (default: 0.8)
    - Automatic resampling from 24kHz to 16kHz if needed
    - Buffering for OpenWakeWord's 1280-sample chunk requirement
    - Configurable keyword models

Architecture:
    AudioRawFrame → Buffer (1280 samples) → OpenWakeWord → Keyword Detection
                                                                  ↓
                                                    InterruptionFrame (if prob > 0.8)

Configuration (via .env):
    KEYWORD_BARGE_IN_ENABLED: Enable/disable the feature (default: true)
    KEYWORD_DETECTION_THRESHOLD: Probability threshold for detection (default: 0.8)
    KEYWORD_MODELS: Comma-separated list of keyword models to load
    KEYWORD_DEBUG_LOGGING: Enable verbose debug logging (default: false)
"""

# =============================================================================
# Standard Library Imports
# =============================================================================
import os
import time
from typing import Optional, List, Set

# =============================================================================
# Third-Party Imports
# =============================================================================
import numpy as np
from dotenv import load_dotenv
from loguru import logger
from scipy import signal as scipy_signal

# =============================================================================
# Pipecat Framework Imports
# =============================================================================
from pipecat.frames.frames import (
    AudioRawFrame,
    Frame,
    InterruptionFrame,
    StartFrame,
    StopFrame,
    UserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

# =============================================================================
# Environment Configuration
# =============================================================================
load_dotenv()

# =============================================================================
# Constants & Configuration
# =============================================================================

# Feature flag: Enable/disable keyword barge-in functionality
KEYWORD_BARGE_IN_ENABLED = os.getenv("KEYWORD_BARGE_IN_ENABLED", "true").lower() == "true"

# Detection threshold: Minimum probability to trigger interruption (0.0 - 1.0)
KEYWORD_DETECTION_THRESHOLD = float(os.getenv("KEYWORD_DETECTION_THRESHOLD", "0.8"))

# Keyword models to load (comma-separated)
# Available: hey_jarvis, hey_mycroft, alexa, stop, hey_rhasspy, etc.
# See: https://github.com/dscripka/openWakeWord#available-models
KEYWORD_MODELS = os.getenv(
    "KEYWORD_MODELS",
    "stop"  # Default to 'stop' keyword
).split(",")

# Debug logging: Enable verbose logging for troubleshooting
KEYWORD_DEBUG_LOGGING = os.getenv("KEYWORD_DEBUG_LOGGING", "false").lower() == "true"

# OpenWakeWord expects 16kHz audio
OWW_SAMPLE_RATE = 16000

# OpenWakeWord requires chunks of 1280 samples (80ms at 16kHz)
OWW_CHUNK_SIZE = 1280

# Cooldown period between detections (in seconds) to prevent rapid-fire interruptions
KEYWORD_COOLDOWN_SECS = float(os.getenv("KEYWORD_COOLDOWN_SECS", "1.0"))


# =============================================================================
# KeywordInterrupter FrameProcessor
# =============================================================================

class KeywordInterrupter(FrameProcessor):
    """
    A Pipecat FrameProcessor that detects keywords using OpenWakeWord
    and triggers immediate TTS interruption for low-latency barge-in.
    
    This processor:
        1. Ingests AudioRawFrames from the pipeline
        2. Buffers audio to meet OpenWakeWord's 1280-sample requirement
        3. Resamples from 24kHz to 16kHz if necessary
        4. Runs keyword detection on each chunk
        5. Pushes InterruptionFrame when keyword detected (prob > threshold)
    
    Attributes:
        _enabled: Whether the processor is enabled
        _threshold: Detection probability threshold
        _models: List of keyword models to detect
        _audio_buffer: Buffer for accumulating audio samples
        _input_sample_rate: Sample rate of incoming audio
        _oww_model: OpenWakeWord model instance
        _last_detection_time: Timestamp of last detection (for cooldown)
        _detected_keywords: Set of keywords detected in current session
    
    Example:
        >>> interrupter = KeywordInterrupter(input_sample_rate=16000)
        >>> # Add to pipeline before LLM/Context Aggregator
        >>> pipeline = Pipeline([
        ...     transport.input(),
        ...     interrupter,  # <-- Add here
        ...     stt,
        ...     user_agg,
        ...     llm,
        ...     tts,
        ...     transport.output(),
        ... ])
    """
    
    def __init__(
        self,
        input_sample_rate: int = 16000,
        enabled: Optional[bool] = None,
        threshold: Optional[float] = None,
        keywords: Optional[List[str]] = None,
        **kwargs
    ):
        """
        Initialize the KeywordInterrupter processor.
        
        Args:
            input_sample_rate: Sample rate of incoming audio (16000 or 24000)
            enabled: Override the KEYWORD_BARGE_IN_ENABLED env var
            threshold: Override the KEYWORD_DETECTION_THRESHOLD env var
            keywords: Override the KEYWORD_MODELS env var
            **kwargs: Additional arguments passed to FrameProcessor
        """
        super().__init__(**kwargs)
        
        # Configuration (use env vars as defaults)
        self._enabled = enabled if enabled is not None else KEYWORD_BARGE_IN_ENABLED
        self._threshold = threshold if threshold is not None else KEYWORD_DETECTION_THRESHOLD
        self._keywords = [k.strip() for k in keywords] if keywords else [k.strip() for k in KEYWORD_MODELS]
        
        # Audio processing state
        self._audio_buffer: np.ndarray = np.array([], dtype=np.float32)
        self._input_sample_rate = input_sample_rate
        
        # OpenWakeWord model (lazy-loaded)
        self._oww_model = None
        self._oww_initialized = False
        
        # Detection state
        self._last_detection_time: float = 0.0
        self._detected_keywords: Set[str] = set()
        
        # Log initialization
        self._log_initialization()
    
    def _log_initialization(self) -> None:
        """Log the processor configuration at initialization."""
        if not self._enabled:
            logger.info("🔇 [KeywordInterrupter] DISABLED via configuration")
            return
        
        logger.info("=" * 60)
        logger.info("✅ [KeywordInterrupter] Initialized")
        logger.info(f"🎯 Keywords: {self._keywords}")
        logger.info(f"📊 Threshold: {self._threshold}")
        logger.info(f"🎵 Input Sample Rate: {self._input_sample_rate}Hz")
        logger.info(f"⏱️ Cooldown: {KEYWORD_COOLDOWN_SECS}s")
        logger.info(f"🔧 Debug Logging: {KEYWORD_DEBUG_LOGGING}")
        logger.info("=" * 60)
    
    def _initialize_openwakeword(self) -> bool:
        """
        Lazy-initialize the OpenWakeWord model.
        
        This is called on first audio frame to avoid loading models
        during pipeline construction.
        
        Returns:
            True if initialization successful, False otherwise
        """
        if self._oww_initialized:
            return self._oww_model is not None
        
        self._oww_initialized = True
        
        try:
            from openwakeword import Model
            
            logger.info("🔄 [KeywordInterrupter] Loading OpenWakeWord models...")
            
            # Build model paths for specified keywords
            # OpenWakeWord includes built-in models for common keywords
            model_paths = []
            for keyword in self._keywords:
                keyword_lower = keyword.lower().replace(" ", "_")
                # OpenWakeWord has built-in models; we can also load custom .onnx files
                # For now, use built-in models by passing model names
                pass
            
            # Initialize OpenWakeWord with specified models
            # The Model class will automatically load built-in models by name
            self._oww_model = Model(
                wakeword_models=self._keywords,  # Load specified keyword models
                inference_framework="onnx",  # Use ONNX for CPU efficiency
            )
            
            logger.info(f"✅ [KeywordInterrupter] OpenWakeWord loaded: {self._keywords}")
            return True
            
        except ImportError as e:
            logger.error(
                f"❌ [KeywordInterrupter] OpenWakeWord not installed. "
                f"Install with: pip install openwakeword"
            )
            self._enabled = False
            return False
            
        except Exception as e:
            logger.error(f"❌ [KeywordInterrupter] Failed to load OpenWakeWord: {e}")
            self._enabled = False
            return False
    
    # -------------------------------------------------------------------------
    # Frame Processing
    # -------------------------------------------------------------------------
    
    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        """
        Process incoming frames from the pipeline.
        
        Handles:
            - StartFrame: Initialize OpenWakeWord model
            - AudioRawFrame: Process audio for keyword detection
            - StopFrame: Cleanup resources
        
        Args:
            frame: The incoming frame to process
            direction: The direction of frame flow in the pipeline
        """
        # Pass frame to parent first for standard processing
        await super().process_frame(frame, direction)
        
        # Skip if disabled
        if not self._enabled:
            return
        
        # Handle pipeline lifecycle frames
        if isinstance(frame, StartFrame):
            await self._handle_start_frame(frame, direction)
        elif isinstance(frame, AudioRawFrame):
            await self._handle_audio_frame(frame, direction)
        elif isinstance(frame, StopFrame):
            await self._handle_stop_frame(frame, direction)
    
    async def _handle_start_frame(self, frame: StartFrame, direction: FrameDirection) -> None:
        """
        Handle StartFrame to initialize the OpenWakeWord model.
        
        Args:
            frame: The StartFrame instance
            direction: The frame direction
        """
        logger.debug("🎬 [KeywordInterrupter] Pipeline started")
        self._initialize_openwakeword()
    
    async def _handle_audio_frame(self, frame: AudioRawFrame, direction: FrameDirection) -> None:
        """
        Process audio frames for keyword detection.
        
        This method:
            1. Converts audio bytes to float32 numpy array
            2. Resamples from input rate to 16kHz if needed
            3. Buffers audio to meet 1280-sample chunk requirement
            4. Runs OpenWakeWord detection on each chunk
            5. Triggers interruption if keyword detected above threshold
        
        Args:
            frame: The AudioRawFrame containing audio data
            direction: The frame direction
        """
        # Skip if OpenWakeWord not initialized
        if not self._oww_model:
            return
        
        try:
            # Convert audio bytes to numpy array (int16)
            audio_int16 = np.frombuffer(frame.audio, dtype=np.int16)
            
            # Convert to float32 normalized to [-1.0, 1.0]
            audio_float32 = audio_int16.astype(np.float32) / 32768.0
            
            # Resample if necessary (OpenWakeWord requires 16kHz)
            if self._input_sample_rate != OWW_SAMPLE_RATE:
                audio_float32 = self._resample_audio(
                    audio_float32,
                    self._input_sample_rate,
                    OWW_SAMPLE_RATE
                )
            
            # Add to buffer
            self._audio_buffer = np.concatenate([self._audio_buffer, audio_float32])
            
            # Process complete chunks (1280 samples each)
            await self._process_audio_chunks(direction)
            
        except Exception as e:
            logger.error(f"❌ [KeywordInterrupter] Audio processing error: {e}")
    
    async def _handle_stop_frame(self, frame: StopFrame, direction: FrameDirection) -> None:
        """
        Handle StopFrame to cleanup resources.
        
        Args:
            frame: The StopFrame instance
            direction: The frame direction
        """
        logger.debug("🛑 [KeywordInterrupter] Pipeline stopped")
        self._audio_buffer = np.array([], dtype=np.float32)
    
    # -------------------------------------------------------------------------
    # Audio Processing Helpers
    # -------------------------------------------------------------------------
    
    def _resample_audio(
        self,
        audio: np.ndarray,
        from_rate: int,
        to_rate: int
    ) -> np.ndarray:
        """
        Resample audio from one sample rate to another.
        
        Uses scipy.signal.resample for high-quality resampling.
        
        Args:
            audio: Audio samples as float32 numpy array
            from_rate: Source sample rate
            to_rate: Target sample rate
        
        Returns:
            Resampled audio as float32 numpy array
        """
        if from_rate == to_rate:
            return audio
        
        # Calculate number of samples in output
        num_samples = int(len(audio) * to_rate / from_rate)
        
        # Resample using scipy
        resampled = scipy_signal.resample(audio, num_samples)
        
        if KEYWORD_DEBUG_LOGGING:
            logger.debug(
                f"🔄 [KeywordInterrupter] Resampled: "
                f"{len(audio)} samples @ {from_rate}Hz → "
                f"{len(resampled)} samples @ {to_rate}Hz"
            )
        
        return resampled.astype(np.float32)
    
    async def _process_audio_chunks(self, direction: FrameDirection) -> None:
        """
        Process buffered audio in 1280-sample chunks for OpenWakeWord.
        
        OpenWakeWord requires exactly 1280 samples (80ms at 16kHz) per inference.
        This method extracts complete chunks from the buffer and runs detection.
        
        Args:
            direction: The frame direction for pushing interruption frames
        """
        while len(self._audio_buffer) >= OWW_CHUNK_SIZE:
            # Extract one chunk
            chunk = self._audio_buffer[:OWW_CHUNK_SIZE]
            self._audio_buffer = self._audio_buffer[OWW_CHUNK_SIZE:]
            
            # Run keyword detection
            await self._detect_keyword(chunk, direction)
    
    async def _detect_keyword(self, chunk: np.ndarray, direction: FrameDirection) -> None:
        """
        Run keyword detection on an audio chunk.
        
        Uses OpenWakeWord to detect keywords and triggers interruption
        if probability exceeds threshold and cooldown has elapsed.
        
        Args:
            chunk: Audio chunk (1280 float32 samples at 16kHz)
            direction: The frame direction for pushing interruption frames
        """
        try:
            # Run OpenWakeWord inference
            # Returns dict like {'stop': 0.85, 'hey_jarvis': 0.12, ...}
            predictions = self._oww_model.predict(chunk)
            
            # Check each keyword for detection
            for keyword, probability in predictions.items():
                if probability >= self._threshold:
                    await self._handle_keyword_detection(keyword, probability, direction)
                    
        except Exception as e:
            logger.error(f"❌ [KeywordInterrupter] Detection error: {e}")
    
    async def _handle_keyword_detection(
        self,
        keyword: str,
        probability: float,
        direction: FrameDirection
    ) -> None:
        """
        Handle a keyword detection event.
        
        Triggers interruption if cooldown has elapsed since last detection.
        
        Args:
            keyword: The detected keyword
            probability: Detection probability (0.0 - 1.0)
            direction: The frame direction for pushing frames
        """
        current_time = time.time()
        
        # Check cooldown
        if current_time - self._last_detection_time < KEYWORD_COOLDOWN_SECS:
            if KEYWORD_DEBUG_LOGGING:
                logger.debug(
                    f"⏳ [KeywordInterrupter] Cooldown active, "
                    f"skipping '{keyword}' ({probability:.2f})"
                )
            return
        
        # Update detection state
        self._last_detection_time = current_time
        self._detected_keywords.add(keyword)
        
        # Log the detection
        logger.info(
            f"🎯 [KeywordInterrupter] DETECTED: '{keyword}' "
            f"(probability: {probability:.2f}, threshold: {self._threshold})"
        )
        
        # Push interruption frames downstream
        # 1. InterruptionFrame stops TTS immediately
        # 2. UserStartedSpeakingFrame signals the pipeline that user is speaking
        logger.info(f"🔴 [KeywordInterrupter] Pushing InterruptionFrame to stop TTS")
        await self.push_frame(InterruptionFrame(), direction)
        
        # Optionally push UserStartedSpeakingFrame to signal VAD
        # This helps the pipeline understand why we're interrupting
        await self.push_frame(UserStartedSpeakingFrame(), direction)
    
    # -------------------------------------------------------------------------
    # Public API
    # -------------------------------------------------------------------------
    
    @property
    def enabled(self) -> bool:
        """Whether the processor is enabled."""
        return self._enabled
    
    @enabled.setter
    def enabled(self, value: bool) -> None:
        """Enable or disable the processor."""
        self._enabled = value
        logger.info(f"🔧 [KeywordInterrupter] {'ENABLED' if value else 'DISABLED'}")
    
    @property
    def detected_keywords(self) -> Set[str]:
        """Set of keywords detected in the current session."""
        return self._detected_keywords.copy()
    
    def reset_detection_state(self) -> None:
        """Reset detection state (clear detected keywords and cooldown)."""
        self._detected_keywords.clear()
        self._last_detection_time = 0.0
        self._audio_buffer = np.array([], dtype=np.float32)
        logger.debug("🔄 [KeywordInterrupter] Detection state reset")
    
    def get_detection_stats(self) -> dict:
        """
        Get detection statistics for monitoring.
        
        Returns:
            Dictionary with detection statistics
        """
        return {
            "enabled": self._enabled,
            "threshold": self._threshold,
            "keywords": self._keywords,
            "detected_keywords": list(self._detected_keywords),
            "last_detection_time": self._last_detection_time,
            "buffer_size": len(self._audio_buffer),
        }
