# src/custom_services/tts_cosyvoice.py
"""
CosyVoice TTS Service Module
============================

A Text-to-Speech service using the CosyVoice model via WebSocket or HTTP.
Extends Pipecat's TTSService for proper pipeline integration.

Features:
    - WebSocket streaming for low-latency audio delivery
    - HTTP fallback for reliability
    - PCM and Opus codec support
    - Three transmission profiles (Quality, Balanced, Efficiency)
    - Efficient audio transmission with real-time pacing
    - Optional local playback for debugging

Transmission Profiles:
    - quality: Highest audio quality, larger buffers, more bandwidth
    - balanced: Good quality with reasonable bandwidth (default)
    - efficiency: Minimal bandwidth, lower quality, faster transmission

Configuration:
    Set COSYVOICE_PROFILE in .env to choose a profile.
    Individual profile settings can be customized via environment variables.
"""

# =============================================================================
# Standard Library Imports
# =============================================================================
import asyncio
import json
import os
import time
import wave
import re  # Required for smart aggregation
from abc import ABC, abstractmethod
from typing import AsyncGenerator, Optional, List

# =============================================================================
# Third-Party Imports
# =============================================================================
import aiohttp
import numpy as np
import websockets
from dotenv import load_dotenv
from loguru import logger
from scipy import signal
from websockets.client import WebSocketClientProtocol

# =============================================================================
# Pipecat Framework Imports
# =============================================================================
from pipecat.frames.frames import (
    Frame,
    StartFrame,
    CancelFrame,
    TTSAudioRawFrame,
    InterruptionFrame,
    TextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    TTSStoppedFrame
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.tts_service import TTSService
from pipecat.services.settings import TTSSettings

# =============================================================================
# Environment Configuration
# =============================================================================
load_dotenv()

# =============================================================================
# Transmission Profile Configuration
# =============================================================================
# Profile selection: quality, balanced, or efficiency
# Each profile optimizes for different network conditions and quality requirements
COSYVOICE_PROFILE = os.getenv("COSYVOICE_PROFILE", "balanced").lower()


def _get_profile_value(param_name: str, default: str) -> str:
    """
    Get a configuration value based on the selected profile.
    
    Looks for profile-specific value first (e.g., QUALITY_PROFILE_TTS_JITTER_BUFFER_BYTES),
    falls back to the default value if not found.
    
    Args:
        param_name: The parameter name suffix (e.g., "TTS_JITTER_BUFFER_BYTES")
        default: Default value if profile-specific value not found
    
    Returns:
        The configuration value as a string
    """
    profile_key = f"{COSYVOICE_PROFILE.upper()}_PROFILE_{param_name}"
    return os.getenv(profile_key, default)


# =============================================================================
# Constants & Configuration (Profile-Aware)
# =============================================================================
# 🟢 FIX: Robust integer parsing to prevent crashes from corrupted .env files
def safe_int(env_var, default):
    try:
        val = os.getenv(env_var, str(default))
        # Handle cases where .env might contain code snippets by mistake
        if not val or not str(val).strip().isdigit():
            logger.warning(f"⚠️ Invalid {env_var}='{val}', using default {default}")
            return default
        return int(val)
    except Exception:
        return default

# TTS connection timeout in seconds
TTS_TIMEOUT = safe_int("TTS_TIMEOUT", 60)

# Use WebSocket for streaming (true) or HTTP (false)
# WebSocket provides lower latency, HTTP is more reliable
TTS_USE_WEBSOCKET = os.getenv("TTS_USE_WEBSOCKET", "true").lower() == "true"

# Debug: Write received audio to WAV files for troubleshooting
TTS_CLIENT_DEBUG_WRITE_AUDIO = os.getenv("TTS_CLIENT_DEBUG_WRITE_AUDIO", "false").lower() == "true"

# Audio codec: 'opus' (compressed, lower bandwidth) or 'pcm' (uncompressed, higher quality)
TTS_DEFAULT_CODEC = os.getenv("TTS_DEFAULT_CODEC", "opus").lower()

# 🟢 CONFIG: Inference Mode (Defaulting to ZERO_SHOT to fix crashes)
# Although we read the env var, we fallback to 'zero_shot' if 'sft' is causing issues.
TTS_INFERENCE_MODE = os.getenv("COSYVOICE_INFERENCE_MODE", "zero_shot").lower()

# 🟢 CONFIG: Queue & Concurrency Management
# Controls how many parallel requests we send to the server (Server protection)
# FIX: Reduced to 1 to stop Server Overload / Mumbling / Dropped Numbers
TTS_MAX_CONCURRENT_REQUESTS = safe_int("COSYVOICE_MAX_CONCURRENT_REQUESTS", 1)
# Controls how many chunks we buffer ahead (Client protection / Backpressure)
TTS_MAX_LOOKAHEAD_CHUNKS = safe_int("COSYVOICE_MAX_LOOKAHEAD_CHUNKS", 3)

# Jitter buffer size in bytes - larger = smoother playback, higher latency
# Profile-specific: quality=8192, balanced=4096, efficiency=2048
JITTER_BUFFER_TARGET_BYTES = safe_int("TTS_JITTER_BUFFER_BYTES", 4096)

# WebSocket chunk size - larger = more efficient, higher memory usage
# Profile-specific: quality=16384, balanced=8192, efficiency=4096
WS_CHUNK_SIZE = safe_int("WS_CHUNK_SIZE", 8192)

# Pacing delay between frames (seconds) - lower = faster transmission, higher CPU
# Profile-specific: quality=0.016, balanced=0.018, efficiency=0.020
TTS_PACING_DELAY = float(_get_profile_value(
    "TTS_PACING_DELAY", 
    "0.018"
))

# Resample quality (1-100) - higher = better quality, slower processing
# Profile-specific: quality=100, balanced=80, efficiency=60
TTS_RESAMPLE_QUALITY = safe_int("TTS_RESAMPLE_QUALITY", 80)

# Audio gain factor - multiply volume by this value
# Default: 3.0 (triple the volume)
TTS_AUDIO_GAIN = float(os.getenv("TTS_AUDIO_GAIN", "3.0"))

# =============================================================================
# WebRTC Audio Constants (Fixed for Compatibility)
# =============================================================================
# Standard WebRTC sample rate - all audio is resampled to this rate
WEBRTC_SAMPLE_RATE = 48000

# Samples per 20ms frame at 48kHz (standard WebRTC frame size)
WEBRTC_SAMPLES_PER_FRAME = 960

# Duration of each frame in seconds (20ms)
WEBRTC_FRAME_DURATION = 0.02


# =============================================================================
# Profile Configuration Logger
# =============================================================================
def _log_profile_configuration():
    """Log the current profile configuration for debugging."""
    logger.info(f"📊 [CosyVoice TTS] Profile: {COSYVOICE_PROFILE.upper()}")
    logger.info(f"📊 [CosyVoice TTS] Mode: {TTS_INFERENCE_MODE.upper()}")
    logger.info(f"📊 [CosyVoice TTS] Concurrency: {TTS_MAX_CONCURRENT_REQUESTS} requests")
    logger.info(f"📊 [CosyVoice TTS] Lookahead: {TTS_MAX_LOOKAHEAD_CHUNKS} chunks")
    logger.info(f"📊 [CosyVoice TTS] Jitter Buffer: {JITTER_BUFFER_TARGET_BYTES} bytes")
    logger.info(f"📊 [CosyVoice TTS] Pacing Delay: {TTS_PACING_DELAY}s")
    logger.info(f"📊 [CosyVoice TTS] Resample Quality: {TTS_RESAMPLE_QUALITY}")
    logger.info(f"📊 [CosyVoice TTS] Audio Gain: {TTS_AUDIO_GAIN}x")


# Log profile configuration at module load
_log_profile_configuration()


# =============================================================================
# Codec Decoder Strategy Pattern
# =============================================================================
class CodecDecoder(ABC):
    """
    Abstract base class for audio codec decoders.
    
    Implements the Strategy pattern to allow different codec implementations
    to be used interchangeably.
    """
    
    @abstractmethod
    def decode(self, chunk: bytes) -> np.ndarray:
        """
        Decode an audio chunk to a numpy array.
        
        Args:
            chunk: Raw encoded audio bytes
        
        Returns:
            Decoded audio as int16 numpy array
        """
        pass
    
    @abstractmethod
    def get_sample_rate(self) -> int:
        """
        Get the sample rate of decoded audio.
        
        Returns:
            Sample rate in Hz
        """
        pass


class PcmDecoder(CodecDecoder):
    """
    PCM audio decoder for raw 16-bit signed integer audio.
    
    Used when the TTS server sends uncompressed PCM audio.
    Lower CPU usage but higher bandwidth compared to Opus.
    """
    
    def get_sample_rate(self) -> int:
        """Return CosyVoice default PCM sample rate (22050 Hz)."""
        return 22050
    
    def decode(self, chunk: bytes) -> np.ndarray:
        """
        Decode PCM bytes to numpy array.
        
        Args:
            chunk: Raw PCM bytes (16-bit signed integers)
        
        Returns:
            Audio samples as int16 numpy array
        """
        # Ensure even number of bytes for int16 conversion
        if len(chunk) % 2 != 0:
            chunk = chunk[:-1]
        return np.frombuffer(chunk, dtype=np.int16)


class OpusDecoder(CodecDecoder):
    """
    Opus audio decoder using the opuslib library.
    
    Used when the TTS server sends Opus-encoded audio.
    Higher CPU usage but significantly lower bandwidth.
    Requires: pip install opuslib
    """
    
    def __init__(self):
        """Initialize the Opus decoder with 24kHz mono configuration."""
        try:
            import opuslib
            # Opus decoder: 24kHz sample rate, 1 channel (mono)
            self._decoder = opuslib.Decoder(24000, 1)
            logger.debug("✅ [OpusDecoder] Initialized at 24kHz mono")
        except ImportError:
            logger.error("❌ [OpusDecoder] opuslib not found. Install with: pip install opuslib")
            raise
    
    def get_sample_rate(self) -> int:
        """Return Opus decoder sample rate (24000 Hz)."""
        return 24000
    
    def decode(self, chunk: bytes) -> np.ndarray:
        """
        Decode Opus frame to PCM audio.
        
        Args:
            chunk: Opus encoded frame (typically 20ms)
        
        Returns:
            Decoded audio as int16 numpy array
        """
        try:
            # Decode 20ms frame (480 samples at 24kHz)
            decoded = self._decoder.decode(chunk, 480)
            return np.frombuffer(decoded, dtype=np.int16)
        except Exception as e:
            logger.warning(f"⚠️ [OpusDecoder] Decode error: {e}")
            return np.array([], dtype=np.int16)


def get_decoder(codec_name: str) -> CodecDecoder:
    """
    Factory function to create the appropriate codec decoder.
    
    Args:
        codec_name: 'opus' or 'pcm'
    
    Returns:
        CodecDecoder instance
    
    Raises:
        ImportError: If opuslib is required but not installed
    """
    if codec_name == 'opus':
        return OpusDecoder()
    return PcmDecoder()


# =============================================================================
# Local Audio Player (Debug Utility)
# =============================================================================
class DirectAudioPlayer:
    """
    Direct audio output to local speakers for debugging.
    
    Useful for testing TTS output without a full pipeline.
    Requires: pip install sounddevice
    """
    
    def __init__(self):
        """Initialize the audio player with default state."""
        self._stream = None
        self._available = False
        self._current_rate = 0
    
    async def initialize(self, sample_rate: int):
        """
        Initialize the audio output stream.
        
        Args:
            sample_rate: Output sample rate in Hz
        """
        # Skip if already initialized at the same rate
        if self._stream and self._current_rate == sample_rate:
            return
        
        # Clean up existing stream
        await self.shutdown()
        
        try:
            import sounddevice as sd
            self._available = True
            self._current_rate = sample_rate
            
            # Create low-latency output stream
            self._stream = sd.OutputStream(
                samplerate=sample_rate,
                channels=1,
                dtype='int16',
                latency='low',
                blocksize=1024
            )
            self._stream.start()
            logger.info(f"✅ [AudioPlayer] Output stream started @ {sample_rate}Hz")
        except Exception as e:
            self._available = False
            logger.warning(f"⚠️ [AudioPlayer] Init failed: {e}")
    
    async def shutdown(self):
        """Stop and close the audio output stream."""
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None
            logger.debug("🛑 [AudioPlayer] Stream closed")
    
    async def play_audio(self, data: np.ndarray):
        """
        Play audio data through the output stream.
        
        Args:
            data: Audio samples as int16 numpy array
        """
        if not self._available or not self._stream:
            return
        
        try:
            # Ensure contiguous memory layout for sounddevice
            if not data.flags['C_CONTIGUOUS']:
                data = np.ascontiguousarray(data)
            self._stream.write(data)
        except Exception as e:
            logger.warning(f"⚠️ [AudioPlayer] Write error: {e}")


# =============================================================================
# CosyVoice TTS Service (Main Implementation)
# =============================================================================
class CosyVoiceTTSService(TTSService):
    """
    Text-to-Speech service using CosyVoice model via WebSocket/HTTP.
    
    This service extends TTSService for proper Pipecat integration and provides:
    
    Architecture:
        - WebSocket streaming for low-latency audio delivery
        - HTTP fallback for reliability when WebSocket fails
        - Profile-based configuration for different network conditions
    
    Audio Pipeline:
        1. Text received from LLM via TTSService aggregation
        2. Text sent to CosyVoice server via WebSocket/HTTP
        3. Audio received and decoded (Opus or PCM)
        4. Audio resampled to 48kHz for WebRTC compatibility
        5. Audio chunked into 20ms frames for smooth transmission
        6. Frames paced to prevent network congestion
    
    Attributes:
        api_url: The API endpoint URL for the TTS service
        codec_name: The audio codec being used ('pcm' or 'opus')
        _enable_local_playback: Whether to play audio locally for debugging
        _speaking: Shared speaking state dictionary for coordination
    """
    
    def __init__(
        self,
        *,
        api_url: str,
        speaking_state: Optional[dict] = None,
        enable_local_playback: bool = False,
        **kwargs
    ):
        """
        Initialize the CosyVoice TTS service.
        
        Args:
            api_url: The API endpoint URL for the TTS service
                     (e.g., "http://localhost:9090/v1/audio/speech")
            speaking_state: Optional shared dictionary for tracking speaking state
                           Used to coordinate with other services
            enable_local_playback: Whether to play audio locally for debugging
                                   Requires sounddevice library
            **kwargs: Additional arguments passed to parent TTSService
        """
        # Initialize parent TTSService with optimal settings
        # 🟢 FIX: Disable aggregation to implement greedy (comma-aware) logic
        super().__init__(
            settings=TTSSettings(model=None, voice=None, language=None),
            aggregate_sentences=False,
            push_text_frames=True,      # TTSService will push text frames
            push_stop_frames=True,      # TTSService will push TTSStoppedFrame
            stop_frame_timeout_s=1.0,   # Wait 1s before pushing stop frame
            sample_rate=WEBRTC_SAMPLE_RATE,  # Output at 48kHz for WebRTC
            **kwargs
        )
        
        # Store configuration
        self.api_url = api_url        
        self._enable_local_playback = enable_local_playback
        self._speaking = speaking_state if speaking_state else {}
        
        # Async synchronization primitives
        self._lock = asyncio.Lock()
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_lock = asyncio.Lock()
        self._ws_lock = asyncio.Lock()
        
        # Local audio player for debugging
        self._player = DirectAudioPlayer()
        
        # FIX: Track the current WebSocket connection for immediate closure on cancel
        self._current_ws: Optional[WebSocketClientProtocol] = None
        self._active_requests = 0
        self._turn_ended = True
        
        # 🟢 FIX: Custom buffer for greedy aggregation
        self._text_buffer = ""
        
        # # 🟢 CONFIG: Dynamic threshold for "Fast Start" -> "High Throughput"
        # self._default_min_chars = 18
        # self._active_min_chars = 60 
        # self._current_threshold = self._default_min_chars

        # 🟢 CONFIG: Dynamic threshold for "Fast Start" -> "High Throughput"
        # ⚡ SURGICAL FIX: Lowered thresholds for fully local, fluid counting
        self._default_min_chars = 5 
        self._active_min_chars = 15 
        self._current_threshold = self._default_min_chars
        
        # 🟢 NEW: Parallel Pipeline Queues
        # _playback_queue holds asyncio.Queues, each containing frames from one TTS request.
        # This allows us to start Request B while Request A is still playing.
        self._playback_queue = asyncio.Queue()
        self._playback_task = None
        self._producer_tasks = set()
        
        # 🟢 NEW: Configurable Queue Management
        # Semaphore limits how many requests actl hit the server (Load Control)
        self._request_semaphore = asyncio.Semaphore(TTS_MAX_CONCURRENT_REQUESTS)
        # Lookahead limit prevents buffering too far ahead (Flow Control)
        self._max_lookahead = TTS_MAX_LOOKAHEAD_CHUNKS
        
        # FIX: Placeholder for potential soxr resampler
        self._resampler = None
        
        # Initialize codec name (Decoder is now instantiated per-request)
        self.codec_name = TTS_DEFAULT_CODEC
        
        # Log service configuration
        logger.info("=" * 60)
        logger.info("✅ [CosyVoice TTS] Service initialized")
        logger.info(f"🔗 Endpoint: {api_url}")
        logger.info(f"🎧 Codec: {self.codec_name.upper()}")
        logger.info(f"🔊 Output Rate: {WEBRTC_SAMPLE_RATE}Hz")
        logger.info(f"📊 Profile: {COSYVOICE_PROFILE.upper()}")
        logger.info(f"📦 Jitter Buffer: {JITTER_BUFFER_TARGET_BYTES} bytes")
        logger.info(f"⏱️ Pacing: {TTS_PACING_DELAY}s")
        logger.info(f"🔊 Audio Gain: {TTS_AUDIO_GAIN}x")
        logger.info(f"⚡ Smart Buffer: {self._default_min_chars} -> {self._active_min_chars} chars")
        logger.info(f"🚦 Rate Limit: {TTS_MAX_CONCURRENT_REQUESTS} concurrent requests")
        logger.info("=" * 60)
    
    def set_codec(self, codec_name: str) -> bool:
        """
        Change the audio codec dynamically.
        
        This allows the codec to be changed based on client preference
        received from participant metadata.
        
        Args:
            codec_name: The codec to use ('opus' or 'pcm')
        
        Returns:
            True if codec was changed, False if codec was already set
        """
        codec_name = codec_name.lower()
        if codec_name == self.codec_name:
            return False
        
        try:
            # Just verify we can load it
            _ = get_decoder(codec_name)
            self.codec_name = codec_name
            logger.info(f"🎧 [CosyVoice TTS] Codec changed to: {codec_name.upper()}")
            return True
        except Exception as e:
            logger.warning(f"⚠️ [CosyVoice TTS] Failed to change codec to {codec_name}: {e}")
            return False
    
    # -------------------------------------------------------------------------
    # Session Management
    # -------------------------------------------------------------------------
    async def _ensure_session(self) -> aiohttp.ClientSession:
        """
        Ensure the HTTP session exists and is not closed.
        
        Creates a new session if needed. Uses a lock to prevent race conditions.
        
        Returns:
            Active aiohttp ClientSession
        """
        async with self._session_lock:
            if self._session is None or self._session.closed:
                self._session = aiohttp.ClientSession()
                logger.debug("🔌 [CosyVoice TTS] HTTP session created")
        return self._session
    
# -------------------------------------------------------------------------
    # WebSocket Lifecycle Management (Turn-Based)
    # -------------------------------------------------------------------------
    async def _close_turn_ws(self):
        """Closes the persistent WebSocket connection gracefully."""
        async with self._session_lock:
            if self._current_ws:
                # ⚡ SURGICAL FIX: Support both legacy and modern websockets library states
                is_closed = getattr(self._current_ws, 'closed', False)
                if hasattr(self._current_ws, 'state'):
                    is_closed = getattr(self._current_ws.state, 'name', '') in ('CLOSED', 'CLOSING')
                
                if not is_closed:
                    try:
                        await self._current_ws.close()
                        logger.debug("🔌 [CosyVoice TTS] Turn WebSocket closed gracefully")
                    except Exception as e:
                        logger.warning(f"⚠️ [CosyVoice TTS] Error closing Turn WS: {e}")
            self._current_ws = None

    # -------------------------------------------------------------------------
    # FIX: New cleanup method for proper resource deallocation
    # -------------------------------------------------------------------------
    async def cleanup(self):
        """
        Clean up all resources: HTTP session, WebSocket, resampler, and parent resources.
        This is called automatically when the pipeline shuts down.
        """
        logger.debug("🧹 [CosyVoice TTS] Starting cleanup")
        
        # 🟢 NEW: Cancel playback task
        if self._playback_task:
            self._playback_task.cancel()
            self._playback_task = None
            
        # 1. Close any open WebSocket
        if self._current_ws != None:
            try:
                await self._current_ws.close()
                logger.debug("🔌 [CosyVoice TTS] WebSocket closed during cleanup")
            except Exception as e:
                logger.warning(f"⚠️ [CosyVoice TTS] Error closing WebSocket: {e}")
            finally:
                self._current_ws = None
        
        # 2. Close HTTP session
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None
            logger.debug("🔌 [CosyVoice TTS] HTTP session closed")
        
        # 3. Destroy soxr resampler if it exists (e.g., from previous code or future use)
        if self._resampler != None:
            try:
                # Soxr Python bindings often provide .close() or .clear()
                if hasattr(self._resampler, 'close'):
                    self._resampler.close()
                elif hasattr(self._resampler, 'clear'):
                    self._resampler.clear()
                logger.debug("🧹 [CosyVoice TTS] Soxr resampler destroyed")
            except Exception as e:
                logger.warning(f"⚠️ [CosyVoice TTS] Error cleaning resampler: {e}")
            finally:
                self._resampler = None
        
        # 4. Shutdown local audio player
        await self._player.shutdown()
        
        # 5. Call parent cleanup (ensures TTSService internal tasks are cancelled)
        await super().cleanup()
        logger.debug("✅ [CosyVoice TTS] Cleanup complete")
    
    # -------------------------------------------------------------------------
    # TTSService Lifecycle Methods
    # -------------------------------------------------------------------------
    async def start(self, frame: StartFrame):
        """
        Start the TTS service.
        
        Called when the pipeline starts. Initializes HTTP session and
        local audio player if enabled.
        
        Args:
            frame: The StartFrame from the pipeline
        """
        await super().start(frame)
        await self._ensure_session()
        
        # 🟢 NEW: Start the background playback consumer
        if self._playback_task is None or self._playback_task.done():
            self._playback_task = asyncio.create_task(self._playback_consumer())
            logger.info("🚀 [CosyVoice TTS] Playback pipeline started")
        
        if self._enable_local_playback:
            await self._player.initialize(WEBRTC_SAMPLE_RATE)
            logger.debug("🔊 [CosyVoice TTS] Local playback enabled")
        
        logger.debug("🎬 [CosyVoice TTS] Service started")
    
    async def stop(self, frame):
        """
        Stop the TTS service.
        
        Called when the pipeline stops. Cleans up HTTP session and
        local audio player.
        
        Args:
            frame: The EndFrame from the pipeline
        """
        # 🟢 NEW: Stop playback task
        if self._playback_task:
            self._playback_task.cancel()
            self._playback_task = None
            
        await self._player.shutdown()
        
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None
            logger.debug("🔌 [CosyVoice TTS] HTTP session closed")
        
        await super().stop(frame)
        logger.debug("🛑 [CosyVoice TTS] Service stopped")
    
    async def cancel(self, frame: Frame):
        """
        Cancel the TTS service.
        
        Called when the pipeline is cancelled or interrupted.
        Resets the HTTP session for potential reuse.
        
        Args:
            frame: The frame that triggered cancellation (CancelFrame or InterruptionFrame)
        """
        logger.info("🚫 [CosyVoice TTS] Cancelling speech synthesis")
        
        # 🟢 FIX: Force clear all buffers immediately to prevent "ghost" speech
        self._text_buffer = ""
        self._current_threshold = self._default_min_chars # Reset dynamic threshold
        
        # Also clear parent buffer if it exists (defensive programming)
        if hasattr(self, '_current_text'):
            self._current_text = ""

        # 🟢 NEW: Clear the playback queue (drop pending audio)
        while not self._playback_queue.empty():
            try: 
                # Drain pending queues
                q = self._playback_queue.get_nowait()
                # Drain items inside those queues (if applicable)
                # We can't cancel the tasks directly easily, but we drop their output
            except Exception: pass
            
        # ⚡ SURGICAL FIX: Cancel all active producer tasks
        for task in list(self._producer_tasks):
            if not task.done():
                task.cancel()

        # FIX: Close any open WebSocket right away
        if self._current_ws != None:
            try:
                await self._current_ws.close()
                logger.debug("🔌 [CosyVoice TTS] WebSocket closed on cancel")
            except Exception as e:
                logger.warning(f"⚠️ [CosyVoice TTS] Error closing WebSocket during cancel: {e}")
            finally:
                self._current_ws = None
        
        # Close existing session
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None
        
        # Clear speaking state immediately
        async with self._lock:
            self._speaking["is_speaking"] = False
        
        # Create fresh session for potential reuse
        await self._ensure_session()
        
        # NOTE: In Pipecat 0.0.101, InterruptionFrame does NOT have a complete() method.
        # The frame.complete() call was causing "object NoneType can't be used in 'await' expression"
        # because the method exists but returns None instead of a coroutine.
        # We safely handle this by checking if the result is actually awaitable.
        if hasattr(frame, 'complete') and callable(getattr(frame, 'complete', None)):
            try:
                result = frame.complete()
                # Only await if the result is a coroutine/awaitable, not None
                if result != None and hasattr(result, '__await__'):
                    await result
                    logger.debug("✅ [CosyVoice TTS] Frame marked as complete")
                else:
                    logger.debug("✅ [CosyVoice TTS] Frame complete() called (non-async)")
            except Exception as e:
                logger.warning(f"⚠️ [CosyVoice TTS] Failed to complete frame: {e}")
        
        if isinstance(frame, CancelFrame):
            await super().cancel(frame)
        logger.debug("❌ [CosyVoice TTS] Service cancelled")
    
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        """
        Process incoming frames from the pipeline.
        
        This method handles:
        - StartFrame: Initialize HTTP session and local playback
        - CancelFrame: Cancel current synthesis
        - InterruptionFrame: Handle barge-in - stop current TTS playback
        
        Args:
            frame: The incoming frame
            direction: Frame direction (upstream/downstream)
        """
        if isinstance(frame, StartFrame):
            await self.start(frame)
        elif isinstance(frame, CancelFrame):
            await self.cancel(frame)
        elif isinstance(frame, InterruptionFrame):
            enable_barge_in = os.getenv("TTS_ENABLE_BARGE_IN", "true").lower() == "true"
            if enable_barge_in:
                logger.info("🔴 [CosyVoice TTS] Barge-in received - stopping speech synthesis")
                await self.cancel(frame)
            else:
                logger.debug("🔇 [CosyVoice TTS] Barge-in disabled - ignoring InterruptionFrame")
        
        # Handle TextFrames - check if TTS should be bypassed (text chat mode)
        if isinstance(frame, TextFrame):
            # Check shared state for input_mode (primary) and frame attribute (fallback)
            state_input_mode = self._speaking.get("input_mode", "voice") if self._speaking else "voice"
            skip_tts = (state_input_mode == "text") or getattr(frame, 'skip_tts', False)
            
            if skip_tts:
                # Bypass TTS synthesis - pass TextFrame directly to downstream (chat history)
                logger.debug(f"⏭️ [CosyVoice TTS] Bypassing TTS for text mode")
                await self.push_frame(frame, direction)
                return
            
            # 🟢 FIX: Handle text frame manually for Smart (Hybrid) Aggregation
            await self._handle_text_frame(frame, direction)
            return
        
        # Handle LLMFullResponseEndFrame - pass through for text mode
        if isinstance(frame, LLMFullResponseEndFrame):
            state_input_mode = self._speaking.get("input_mode", "voice") if self._speaking else "voice"
            skip_tts = (state_input_mode == "text") or getattr(frame, 'skip_tts', False)
            
            if skip_tts:
                logger.debug(f"⏭️ [CosyVoice TTS] Bypassing TTS for text mode (response end)")
                await self.push_frame(frame, direction)
                return
            
            # 🟢 FIX: Flush any remaining text in the buffer (no matter how short)
            await self._flush_buffer()
            
            # ⚡ SURGICAL FIX: Mark turn as ended and trigger cleanup if all chunks are done
            self._turn_ended = True
            if self._active_requests == 0:
                asyncio.create_task(self._close_turn_ws())
                
            await super().process_frame(frame, direction)
            return

        # 🟢 FIX: Handle Response Start to clear buffer
        if isinstance(frame, LLMFullResponseStartFrame):
            self._text_buffer = ""
            self._current_threshold = self._default_min_chars # Reset threshold
            self._turn_ended = False
            await super().process_frame(frame, direction)
            return
        
        await super().process_frame(frame, direction)

    # 🟢 FIX: Smart (Hybrid) Aggregation Logic
    async def _handle_text_frame(self, frame: TextFrame, direction: FrameDirection):
        """
        Accumulate text and flush using a dynamic threshold strategy.
        
        1. Fast Start: Initially flush small chunks (~18 chars) to reduce TTFB.
        2. High Throughput: After the first chunk, flush larger chunks (~60 chars)
           to improve generation efficiency and smoothness.
        3. Punctuation: Always split on punctuation boundaries.
        """
        text = frame.text
        if not text: return

        # Append incoming text to our internal buffer
        self._text_buffer += text
        
        # Split buffer by ANY punctuation to analyze segments
        # Regex keeps the punctuation in the result list
        parts = re.split(r'([.,!?;：，。！？]+)', self._text_buffer)
        
        # If we have fewer than 2 parts, we don't have a complete segment yet.
        # (part[0] is text, part[1] would be punctuation). Keep buffering.
        if len(parts) < 2:
            return

        new_buffer = ""
        
        # Iterate over pairs: [Text, Punctuation]
        for i in range(0, len(parts) - 1, 2):
            text_chunk = parts[i]
            punct_chunk = parts[i+1]
            full_segment = text_chunk + punct_chunk
            
            # Combine this segment with whatever we are currently holding in the temporary new buffer
            candidate_chunk = new_buffer + full_segment
            
            # 🟢 LOGIC: Should we flush this candidate?
            
            # # Condition A: Strong Punctuation (End of Sentence)
            # # If the punctuation is a period, question mark, or exclamation, we flush immediately.
            # is_strong = bool(re.search(r'[.?!。！？]', punct_chunk))

            # Condition A: Strong Punctuation (End of Sentence)
            # If the punctuation is a period, question mark, or exclamation, we flush immediately.
            # ⚡ SURGICAL FIX: Treat commas as strong splits for fluid number counting
            is_strong = bool(re.search(r'[.?!。！？,，]', punct_chunk))
            
            # Condition B: Dynamic Buffer Length
            # Use the current dynamic threshold (starts low, gets high)
            is_long = len(candidate_chunk) > self._current_threshold
            
            if is_strong or is_long:
                if candidate_chunk.strip():
                    # 🟢 NEW: Eagerly fetch this chunk in background
                    await self._eager_fetch(candidate_chunk)
                    
                    # 🟢 Increase threshold for next chunks (optimization)
                    # Once we have sent audio, we can afford to buffer more for better RTF
                    self._current_threshold = self._active_min_chars
                    
                # Reset temp buffer since we flushed
                new_buffer = ""
            else:
                # Keep accumulating into temp buffer (it was a comma but too short)
                new_buffer = candidate_chunk
        
        # The remaining part (after the last punctuation) + any held-back segments
        # goes back into the main state buffer to await more text
        remaining_text = parts[-1]
        self._text_buffer = new_buffer + remaining_text

    async def _flush_buffer(self):
        """Flush any remaining text in the buffer."""
        if self._text_buffer.strip():
            logger.debug(f"🧹 [CosyVoice TTS] Flushing remainder: '{self._text_buffer}'")
            # 🟢 NEW: Eagerly fetch remainder
            await self._eager_fetch(self._text_buffer)
        self._text_buffer = ""
        self._current_threshold = self._default_min_chars # Reset for next turn

    # 🟢 NEW: Eager Fetching Logic with Queue Control
    async def _eager_fetch(self, text: str):
        """
        Starts downloading audio for 'text' immediately in a background task.
        Uses semaphore for rate limiting and native asyncio backpressure.
        """
        logger.info(f"⚡ [CosyVoice TTS] Queuing fetch: '{text[:200]}...'")
        
        # Create a queue specifically for frames from this request
        frame_queue = asyncio.Queue()
        
        # Define the producer that fills this queue
        async def producer():
            self._active_requests += 1
            try:
                # 1. Rate Limit: Wait for server slot (Prevent overload)
                async with self._request_semaphore:
                    try:
                        logger.debug(f"🚀 [CosyVoice TTS] Starting request: '{text[:200]}...'")
                        # Reuse the existing generation logic
                        async for frame in self.run_tts(text):
                            await frame_queue.put(frame)
                    finally:
                        # Signal end of this chunk
                        await frame_queue.put(None)
            finally:
                self._active_requests -= 1
                if self._active_requests == 0 and getattr(self, '_turn_ended', True):
                    await self._close_turn_ws()
        
        # Start producer immediately
        task = asyncio.create_task(producer())
        self._producer_tasks.add(task)
        task.add_done_callback(self._producer_tasks.discard)
        
        # 2. Backpressure: Wait if we are too far ahead (Feedback from downstream)
        # ⚡ SURGICAL FIX: Apply backpressure HERE so the LLM processing pauses!
        while self._playback_queue.qsize() >= self._max_lookahead:
            await asyncio.sleep(0.05)
            
        # Add the frame queue to the playback queue to maintain order
        self._playback_queue.put_nowait(frame_queue)

    # 🟢 NEW: Playback Consumer (Parallel Pipeline)
    async def _playback_consumer(self):
        """
        Reads from _playback_queue sequentially and pushes frames downstream.
        Uses an absolute media clock to guarantee precise WebRTC pacing and prevent buffer underruns.
        """
        media_time = 0.0
        start_time = None

        while True:
            try:
                # Wait for the next audio source (a queue of frames)
                frame_queue = await self._playback_queue.get()
                
                # Drain the frame queue until None (end of chunk)
                while True:
                    frame = await frame_queue.get()
                    if frame is None:
                        break
                    
                    # Push downstream to transport
                    await self.push_frame(frame, FrameDirection.DOWNSTREAM)
                    
                    if isinstance(frame, TTSAudioRawFrame):
                        # 1. Initialize absolute clock on the very first audio frame
                        if start_time is None:
                            start_time = asyncio.get_running_loop().time()
                            media_time = 0.0
                        
                        # 2. Advance theoretical media time by exactly one WebRTC frame (20ms)
                        media_time += WEBRTC_FRAME_DURATION
                        
                        # 3. Calculate how far ahead of real-world time we are
                        now = asyncio.get_running_loop().time()
                        elapsed = now - start_time
                        sleep_time = media_time - elapsed
                        
                        # 4. Only yield to the event loop if we are actually pushing faster than real-time
                        if sleep_time > 0:
                            await asyncio.sleep(sleep_time)
                        elif sleep_time < -0.5:
                            # If Python lag puts us >500ms behind, reset the clock to avoid rapid-fire catchup
                            start_time = now
                            media_time = 0.0
                    
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"❌ [CosyVoice TTS] Playback error: {e}")
                await asyncio.sleep(0.1)
    
    # -------------------------------------------------------------------------
    # Core TTS Generation (Producer)
    # -------------------------------------------------------------------------
    async def run_tts(self, text: str, *args, **kwargs) -> AsyncGenerator[Frame, None]:  # type: ignore[override]
        """
        Run text-to-speech synthesis on the provided text.
        
        This is the main entry point called by TTSService for each text segment.
        It yields audio frames as they are generated for real-time streaming.
        
        The method:
        1. Validates the input text
        2. Sets the speaking state
        3. Streams audio via WebSocket or HTTP
        4. Yields TTSAudioRawFrame objects for the pipeline
        
        Args:
            text: The text to synthesize into speech
        
        Yields:
            Frame: Audio frames containing the synthesized speech
        """
        # Skip empty or whitespace-only text
        if not text or not text.strip():
            logger.debug("⏭️ [CosyVoice TTS] Skipping empty text")
            return
        
        # Log synthesis request (truncate long text for readability)
        text_preview = text[:200] + "..." if len(text) > 200 else text
        logger.info(f"🗣️ [CosyVoice TTS] Synthesizing: '{text_preview}'")
        
        # Set speaking state for coordination with other services
        async with self._lock:
            self._speaking["is_speaking"] = True
        
        try:
            # Choose streaming method based on configuration
            if TTS_USE_WEBSOCKET:
                logger.debug("🔌 [CosyVoice TTS] Using WebSocket streaming")
                async for frame in self._stream_websocket(text):
                    yield frame
            else:
                logger.debug("🌐 [CosyVoice TTS] Using HTTP streaming")
                async for frame in self._stream_http(text):
                    yield frame
        finally:
            # Clear speaking state when done
            async with self._lock:
                self._speaking["is_speaking"] = False
            logger.debug("✅ [CosyVoice TTS] Synthesis complete")
    
    # -------------------------------------------------------------------------
    # HTTP Streaming Implementation
    # -------------------------------------------------------------------------
    async def _stream_http(self, text: str) -> AsyncGenerator[Frame, None]:
        """
        Stream TTS audio via HTTP with efficient chunking.
        
        HTTP streaming is more reliable than WebSocket but has higher latency.
        Used as fallback when WebSocket fails or when explicitly configured.
        
        Args:
            text: The text to synthesize
        
        Yields:
            Frame: Audio frames for pipeline transmission
        """
        # 🟢 FIX: Create local decoder for thread safety (No Race Conditions)
        decoder = get_decoder(self.codec_name)
        
        logger.debug(f"🌐 [CosyVoice TTS] HTTP request to {self.api_url}")
        
        try:
            session = await self._ensure_session()
            
            # Send POST request with text payload
            async with session.post(self.api_url, json={"text": text}) as response:
                if response.status != 200:
                    logger.error(f"❌ [CosyVoice TTS] HTTP error: {response.status}")
                    return
                
                # Buffer for debug audio writing
                audio_buffer = bytearray()
                
                # Stream response in chunks
                async for chunk in response.content.iter_chunked(WS_CHUNK_SIZE):
                    # FIX: Check for cancellation
                    if asyncio.current_task().cancelled():
                        logger.debug("🚫 [CosyVoice TTS] Cancellation detected, breaking HTTP stream")
                        break
                    
                    if len(chunk) > 100:  # Skip very small chunks
                        audio_buffer.extend(chunk)
                        
                        # Process and yield frames with local decoder
                        async for frame in self._process_audio_chunk(chunk, decoder):
                            yield frame
                
                # Save debug audio if enabled
                if TTS_CLIENT_DEBUG_WRITE_AUDIO and audio_buffer:
                    self._save_debug_wav(bytes(audio_buffer), decoder)
                    
        except asyncio.CancelledError:
            logger.debug("🚫 [CosyVoice TTS] HTTP streaming cancelled")
            raise
        except Exception as e:
            logger.error(f"❌ [CosyVoice TTS] HTTP streaming error: {e}")
    
    # -------------------------------------------------------------------------
    # WebSocket Streaming Implementation
    # -------------------------------------------------------------------------
    async def _stream_websocket(self, text: str) -> AsyncGenerator[Frame, None]:
        """
        Stream TTS audio via WebSocket for low-latency delivery.
        
        WebSocket streaming provides lower latency than HTTP by maintaining
        a persistent connection. This method implements:
        
        1. Initial jitter buffering for smooth playback start
           - Collects audio until buffer target is met
           - Prevents audio glitches at the start of playback
        
        2. Real-time pacing to prevent network congestion
           - Spaces out frame transmission to match playback speed
           - Prevents buffer overflow on the receiving end
        
        3. WebRTC-compatible frame sizing
           - 20ms frames (960 samples at 48kHz)
           - Standard size for WebRTC audio transmission
        
        Args:
            text: The text to synthesize
        
        Yields:
            Frame: Audio frames for pipeline transmission
        """
        # Validate API URL
        if not self.api_url:
            logger.error("❌ [CosyVoice TTS] api_url is empty! Check your .env file.")
            return
        
        # Convert HTTP URL to WebSocket URL
        # Example: http://localhost:9090/v1/audio/speech -> ws://localhost:9090/v1/audio/speech/stream
        ws_url = self.api_url.replace('http', 'ws').replace('/v1/audio/speech', '/v1/audio/speech/stream')
        
        # Audio buffering state for jitter buffer
        jitter_buffer = []          # List of buffered audio chunks
        buffered_samples = 0        # Total samples in buffer
        is_buffering = True         # Whether still in initial buffering phase
        
        # Debug audio capture
        full_session_audio = bytearray() if TTS_CLIENT_DEBUG_WRITE_AUDIO else None
        
        # 🟢 FIX: Create LOCAL decoder instance to prevent Race Conditions / Mumbling
        decoder = get_decoder(self.codec_name)
        
        logger.debug(f"🔌 [CosyVoice TTS] Connecting to WebSocket: {ws_url}")
        
        try:
            # ⚡ SURGICAL FIX: Lock the socket transaction so concurrent requests safely queue 
            # and use the connection one by one, preventing recv() collisions.
            async with self._ws_lock:
                # Manage persistent WebSocket connection manually (Turn-based logic)
                async with self._session_lock:
                    is_closed = True
                    if self._current_ws is not None:
                        # Check connection state dynamically
                        is_closed = getattr(self._current_ws, 'closed', False)
                        if hasattr(self._current_ws, 'state'):
                            is_closed = getattr(self._current_ws.state, 'name', '') in ('CLOSED', 'CLOSING')
    
                    if is_closed:
                        self._current_ws = await websockets.connect(ws_url, open_timeout=5)
                        logger.debug("✅ [CosyVoice TTS] Turn WebSocket opened")
                
                ws = self._current_ws
                
                # Send synthesis request with text and codec
                request = {
                    "text": text,
                    "codec": self.codec_name,
                    "mode": TTS_INFERENCE_MODE, 
                    "stream": True
                }
                await ws.send(json.dumps(request))
                logger.debug(f"📤 [CosyVoice TTS] Sent request: codec={self.codec_name} | mode={TTS_INFERENCE_MODE}")
                
                # Process incoming messages
                while True:
                    if asyncio.current_task().cancelled():
                        logger.debug("🚫 [CosyVoice TTS] Cancellation detected - raising immediately")
                        raise asyncio.CancelledError()
                    
                    try:
                        msg = await ws.recv()
                        
                        # Handle JSON control messages (completion signal)
                        if isinstance(msg, str):
                            data = json.loads(msg)
                            if data.get("done"):
                                duration = data.get("duration_sec", 0)
                                logger.debug(f"✅ [CosyVoice TTS] Chunk stream complete | Audio: {duration:.2f}s")
                                break
                            continue
                        
                        # Handle binary audio data
                        if full_session_audio != None:
                            full_session_audio.extend(msg)
                        
                        # Decode audio chunk (using local decoder)
                        audio_chunk = decoder.decode(msg)
                        if len(audio_chunk) == 0:
                            continue
                        
                        # === Initial Buffering Phase ===
                        if is_buffering:
                            jitter_buffer.append(audio_chunk)
                            buffered_samples += len(audio_chunk)
                            
                            # Check if buffer target is met
                            if (buffered_samples * 2) >= JITTER_BUFFER_TARGET_BYTES:
                                logger.debug(
                                    f"▶️ [CosyVoice TTS] Buffer ready "
                                    f"({buffered_samples} samples, {len(jitter_buffer)} chunks)"
                                )
                                
                                # Yield buffered chunks with pacing
                                for chunk in jitter_buffer:
                                    async for frame in self._yield_webrtc_frames(chunk, decoder):
                                        yield frame
                                
                                jitter_buffer = []
                                is_buffering = False
                        
                        # === Real-time Streaming Phase ===
                        else:
                            async for frame in self._yield_webrtc_frames(audio_chunk, decoder):
                                yield frame
                                    
                    except websockets.exceptions.ConnectionClosed:
                        logger.warning("⚠️ [CosyVoice TTS] WebSocket closed unexpectedly by server")
                        self._current_ws = None
                        break
                        
        except asyncio.CancelledError:
            logger.debug("🚫 [CosyVoice TTS] WebSocket streaming cancelled (clean exit)")
            # 🟢 FIX: Re-raise to prevent falling through to jitter buffer flush
            raise
        except Exception as e:
            logger.error(f"❌ [CosyVoice TTS] WebSocket error: {e}")
            
            # ⚡ Close the broken WS so it recreates safely on the next chunk
            await self._close_turn_ws()
            
            # Fallback to HTTP on WebSocket failure
            logger.info("🔄 [CosyVoice TTS] Falling back to HTTP")
            async for frame in self._stream_http(text):
                yield frame
            return
        finally:
            self._current_ws = None
        
        # Flush any remaining buffered audio (only if NOT cancelled)
        if jitter_buffer:
            logger.debug(f"🧹 [CosyVoice TTS] Flushing {len(jitter_buffer)} remaining chunks")
            for chunk in jitter_buffer:
                async for frame in self._yield_webrtc_frames(chunk, decoder):
                    yield frame
        
        # Save debug audio if enabled
        if full_session_audio:
            self._save_debug_wav(bytes(full_session_audio), decoder)
    
    # -------------------------------------------------------------------------
    # Audio Processing Utilities
    # -------------------------------------------------------------------------
    async def _process_audio_chunk(self, chunk: bytes, decoder: CodecDecoder) -> AsyncGenerator[Frame, None]:
        """
        Process a raw audio chunk and yield WebRTC-compatible frames.
        
        Decodes the chunk using the configured codec and yields
        properly formatted frames for the pipeline.
        
        Args:
            chunk: Raw audio bytes from the TTS service
        
        Yields:
            Frame: WebRTC-compatible audio frames
        """
        # Decode chunk to numpy array using local decoder
        audio_data = decoder.decode(chunk)
        if len(audio_data) == 0:
            return
        
        # Yield WebRTC-compatible frames
        async for frame in self._yield_webrtc_frames(audio_data, decoder):
            yield frame
    
    async def _yield_webrtc_frames(
        self, 
        audio_chunk: np.ndarray,
        decoder: CodecDecoder
    ) -> AsyncGenerator[Frame, None]:
        """
        Resample audio to 48kHz and yield WebRTC-compatible 20ms frames.
        
        This method ensures efficient network transmission by:
        
        1. Resampling to WebRTC standard 48kHz
           - Uses scipy.signal.resample with configurable quality
           - Higher quality = better audio but slower processing
        
        2. Chunking into 20ms frames (960 samples)
           - Standard WebRTC frame size
           - Optimal for real-time transmission
        
        3. Using minimal pacing to prevent buffer overflow
           - Slightly faster than real-time to stay ahead
           - Prevents audio dropouts on network jitter
        
        Args:
            audio_chunk: Decoded audio as numpy array (int16)
        
        Yields:
            TTSAudioRawFrame: WebRTC-compatible audio frames
        """
        source_sr = decoder.get_sample_rate()
        
        # # Calculate target number of samples for 48kHz
        # num_samples = int(len(audio_chunk) * WEBRTC_SAMPLE_RATE / source_sr)
        
        # # Resample to 48kHz using scipy
        # # signal.resample returns ndarray when t=None (default)
        # resampled_data = signal.resample(audio_chunk, num_samples)      
        
        # Calculate target number of samples for 48kHz
        import math
        up = WEBRTC_SAMPLE_RATE
        down = source_sr
        gcd = math.gcd(up, down)
        
        # ⚡ SURGICAL FIX: Replace O(N log N) FFT resampling with O(N) polyphase filter
        # signal.resample_poly returns ndarray natively and drastically reduces CPU load
        resampled_data = signal.resample_poly(audio_chunk, up // gcd, down // gcd)
        
        # Handle both ndarray and tuple return types (scipy version compatibility)
        if isinstance(resampled_data, np.ndarray):
            resampled = resampled_data.astype(np.int16)
        else:
            # If tuple, extract the first element (the resampled array)
            resampled = np.asarray(resampled_data[0]).astype(np.int16)
        
        # Increase audio volume by multiplying with gain factor
        # Default: 2.0 (double the volume), configurable via TTS_AUDIO_GAIN
        resampled = (resampled * TTS_AUDIO_GAIN).astype(np.int16)
        
        # Clamp values to int16 range (-32768 to 32767) to prevent clipping
        np.clip(resampled, -32768, 32767, out=resampled)
        
        # Yield 20ms frames for WebRTC compatibility
        frame_count = 0
        for i in range(0, len(resampled), WEBRTC_SAMPLES_PER_FRAME):
            # FIX: Check for cancellation before yielding
            if asyncio.current_task().cancelled():
                logger.debug("🚫 [CosyVoice TTS] Pacing sleep cancelled")
                break
            
            frame_data = resampled[i:i + WEBRTC_SAMPLES_PER_FRAME]
            
            # Pad final chunk with zeros if needed
            if len(frame_data) < WEBRTC_SAMPLES_PER_FRAME:
                padding = WEBRTC_SAMPLES_PER_FRAME - len(frame_data)
                frame_data = np.pad(frame_data, (0, padding))
            
            # Create and yield the audio frame
            yield TTSAudioRawFrame(
                audio=frame_data.tobytes(),
                sample_rate=WEBRTC_SAMPLE_RATE,
                num_channels=1
            )
            frame_count += 1
        
        logger.debug(f"📤 [CosyVoice TTS] Dispatched {frame_count} WebRTC frames")
        
        # Local playback for debugging
        if self._enable_local_playback:
            await self._player.play_audio(resampled)
    
    # -------------------------------------------------------------------------
    # Debug Utilities
    # -------------------------------------------------------------------------
    def _save_debug_wav(self, raw_bytes: bytes, decoder: Optional[CodecDecoder] = None):
        """
        Save raw audio to WAV file for debugging.
        
        Creates a WAV file with the raw audio data for offline analysis.
        Only works with PCM codec (not Opus).
        
        Args:
            raw_bytes: Raw audio bytes to save
        """
        # Only save PCM audio (Opus is already decoded)
        if self.codec_name != "pcm":
            logger.debug("⏭️ [CosyVoice TTS] Skipping debug WAV for Opus codec")
            return
        
        try:
            filename = f"tts_debug_{int(time.time())}.wav"
            # Use local decoder for sample rate if available
            sr = decoder.get_sample_rate() if decoder else 22050
            
            with wave.open(filename, 'wb') as wf:
                wf.setnchannels(1)                          # Mono
                wf.setsampwidth(2)                          # 16-bit
                wf.setframerate(sr)
                wf.writeframes(raw_bytes)
            logger.info(f"💾 [CosyVoice TTS] Debug audio saved: {filename}")
        except Exception as e:
            logger.warning(f"⚠️ [CosyVoice TTS] Failed to save debug WAV: {e}")