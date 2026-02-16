# src/custom_services/tts_cosyvoice.py
"""
CosyVoice TTS Service Module

This module provides a Text-to-Speech service using the CosyVoice model
via WebSocket or HTTP connection. It extends Pipecat's TTSService for
proper integration with the pipeline framework.

Features:
    - WebSocket-based streaming for low-latency audio delivery
    - HTTP fallback for reliability
    - PCM and Opus codec support
    - Efficient audio transmission with real-time pacing
    - Optional local playback for debugging
"""

# =============================================================================
# Standard Library Imports
# =============================================================================
import asyncio
import hashlib
import io
import json
import os
import re
import time
import wave
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import AsyncGenerator, Optional

# =============================================================================
# Third-Party Imports
# =============================================================================
import aiohttp
import numpy as np
import websockets
from dotenv import load_dotenv
from loguru import logger
from scipy import signal

# =============================================================================
# Pipecat Framework Imports
# =============================================================================
from pipecat.frames.frames import (
    Frame,
    StartFrame,
    CancelFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
)
from pipecat.services.tts_service import TTSService

# =============================================================================
# Environment Configuration
# =============================================================================
load_dotenv()

# =============================================================================
# Constants & Configuration
# =============================================================================
TTS_TIMEOUT = int(os.getenv("TTS_TIMEOUT", "60"))
TTS_USE_WEBSOCKET = os.getenv("TTS_USE_WEBSOCKET", "true").lower() == "true"
TTS_CLIENT_DEBUG_WRITE_AUDIO = os.getenv("TTS_CLIENT_DEBUG_WRITE_AUDIO", "false").lower() == "true"
TTS_DEFAULT_CODEC = os.getenv("TTS_DEFAULT_CODEC", "opus").lower()  # 'opus' or 'pcm'
JITTER_BUFFER_TARGET_BYTES = int(os.getenv("TTS_JITTER_BUFFER_BYTES", "4096"))

# WebRTC audio parameters for efficient transmission
WEBRTC_SAMPLE_RATE = 48000  # Standard WebRTC sample rate
WEBRTC_SAMPLES_PER_FRAME = 960  # 20ms @ 48kHz = 960 samples
WEBRTC_FRAME_DURATION = 0.02  # 20ms in seconds


# =============================================================================
# Codec Decoder Strategy
# =============================================================================
class CodecDecoder(ABC):
    """Abstract base class for audio codec decoders."""
    
    @abstractmethod
    def decode(self, chunk: bytes) -> np.ndarray:
        """Decode audio chunk to numpy array."""
        pass
    
    @abstractmethod
    def get_sample_rate(self) -> int:
        """Get the sample rate of decoded audio."""
        pass


class PcmDecoder(CodecDecoder):
    """PCM audio decoder for raw 16-bit audio."""
    
    def get_sample_rate(self) -> int:
        return 22050  # CosyVoice default PCM sample rate
    
    def decode(self, chunk: bytes) -> np.ndarray:
        # Safety: Ensure we have an even number of bytes for int16
        if len(chunk) % 2 != 0:
            chunk = chunk[:-1]
        return np.frombuffer(chunk, dtype=np.int16)


class OpusDecoder(CodecDecoder):
    """Opus audio decoder using opuslib."""
    
    def __init__(self):
        try:
            import opuslib
            self._decoder = opuslib.Decoder(24000, 1)  # 24kHz mono
        except ImportError:
            logger.error("❌ opuslib not found. Install it for OPUS support.")
            raise
    
    def get_sample_rate(self) -> int:
        return 24000
    
    def decode(self, chunk: bytes) -> np.ndarray:
        try:
            decoded = self._decoder.decode(chunk, 480)  # 20ms frame
            return np.frombuffer(decoded, dtype=np.int16)
        except Exception as e:
            logger.warning(f"Opus decode error: {e}")
            return np.array([], dtype=np.int16)


def get_decoder(codec_name: str) -> CodecDecoder:
    """Factory function to get the appropriate codec decoder."""
    if codec_name == 'opus':
        return OpusDecoder()
    return PcmDecoder()


# =============================================================================
# Local Audio Player (for debugging)
# =============================================================================
class DirectAudioPlayer:
    """Direct audio output for local debugging."""
    
    def __init__(self):
        self._stream = None
        self._available = False
        self._current_rate = 0
    
    async def initialize(self, sample_rate: int):
        if self._stream and self._current_rate == sample_rate:
            return
        await self.shutdown()
        try:
            import sounddevice as sd
            self._available = True
            self._current_rate = sample_rate
            self._stream = sd.OutputStream(
                samplerate=sample_rate, channels=1, dtype='int16',
                latency='low', blocksize=1024
            )
            self._stream.start()
            logger.info(f"✅ [Audio] Output Stream started @ {sample_rate}Hz")
        except Exception as e:
            self._available = False
            logger.warning(f"⚠️  [Audio] Output init failed: {e}")
    
    async def shutdown(self):
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None
    
    async def play_audio(self, data: np.ndarray):
        if self._available and self._stream:
            try:
                if not data.flags['C_CONTIGUOUS']:
                    data = np.ascontiguousarray(data)
                self._stream.write(data)
            except Exception as e:
                logger.warning(f"⚠️  [Audio] Write error: {e}")


# =============================================================================
# CosyVoice TTS Service
# =============================================================================
class CosyVoiceTTSService(TTSService):
    """
    Text-to-Speech service using CosyVoice model via WebSocket/HTTP.
    
    This service extends TTSService for proper Pipecat integration and provides:
    - WebSocket streaming for low-latency audio delivery
    - HTTP fallback for reliability
    - Efficient audio transmission with real-time pacing
    - PCM and Opus codec support
    
    Attributes:
        api_url: The API endpoint URL for the TTS service.
        codec_name: The audio codec being used ('pcm' or 'opus').
        _enable_local_playback: Whether to play audio locally for debugging.
        _speaking: Shared speaking state dictionary.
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
            api_url: The API endpoint URL for the TTS service.
            speaking_state: Optional shared dictionary for tracking speaking state.
            enable_local_playback: Whether to play audio locally for debugging.
            **kwargs: Additional arguments passed to parent TTSService.
        """
        # Configure TTSService with optimal settings
        super().__init__(
            aggregate_sentences=True,  # Let TTSService handle text aggregation
            push_text_frames=True,     # TTSService will push text frames
            push_stop_frames=True,     # TTSService will push TTSStoppedFrame
            stop_frame_timeout_s=1.0,  # Wait 1s before pushing stop frame
            sample_rate=WEBRTC_SAMPLE_RATE,  # Output at 48kHz for WebRTC
            **kwargs
        )
        
        self.api_url = api_url
        self._enable_local_playback = enable_local_playback
        self._speaking = speaking_state if speaking_state else {}
        self._lock = asyncio.Lock()
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_lock = asyncio.Lock()
        
        # Local audio player for debugging
        self._player = DirectAudioPlayer()
        
        # Initialize codec decoder
        self.codec_name = TTS_DEFAULT_CODEC
        try:
            self._decoder = get_decoder(self.codec_name)
        except Exception:
            logger.warning(f"⚠️ Failed to load {self.codec_name}, falling back to PCM")
            self.codec_name = "pcm"
            self._decoder = get_decoder("pcm")
        
        logger.info(f"✅ [CosyVoice TTS] Service initialized")
        logger.info(f"🔗 Endpoint: {api_url}")
        logger.info(f"🎧 Codec: {self.codec_name.upper()}")
        logger.info(f"🎼 Input Rate: {self._decoder.get_sample_rate()}Hz")
        logger.info(f"🔊 Output Rate: {WEBRTC_SAMPLE_RATE}Hz")
    
    # -------------------------------------------------------------------------
    # Session Management
    # -------------------------------------------------------------------------
    async def _ensure_session(self) -> aiohttp.ClientSession:
        """Ensure the HTTP session exists and is not closed."""
        async with self._session_lock:
            if self._session is None or self._session.closed:
                self._session = aiohttp.ClientSession()
        return self._session
    
    # -------------------------------------------------------------------------
    # TTSService Lifecycle Methods
    # -------------------------------------------------------------------------
    async def start(self, frame: StartFrame):
        """Start the TTS service."""
        await super().start(frame)
        await self._ensure_session()
        if self._enable_local_playback:
            await self._player.initialize(WEBRTC_SAMPLE_RATE)
        logger.debug("🎬 [CosyVoice TTS] Service started")
    
    async def stop(self, frame):
        """Stop the TTS service."""
        await self._player.shutdown()
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None
        await super().stop(frame)
        logger.debug("🛑 [CosyVoice TTS] Service stopped")
    
    async def cancel(self, frame: CancelFrame):
        """Cancel the TTS service."""
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None
        await self._ensure_session()
        await super().cancel(frame)
        logger.debug("❌ [CosyVoice TTS] Service cancelled")
    
    # -------------------------------------------------------------------------
    # Core TTS Implementation (Abstract Method)
    # -------------------------------------------------------------------------
    async def run_tts(self, text: str) -> AsyncGenerator[Frame, None]:  # type: ignore[override]
        """
        Run text-to-speech synthesis on the provided text.
        
        This is the main entry point called by TTSService for each text segment.
        It yields audio frames as they are generated.
        
        Args:
            text: The text to synthesize into speech.
        
        Yields:
            Frame: Audio frames containing the synthesized speech.
        """
        if not text or not text.strip():
            return
        
        logger.info(f"🗣️  [CosyVoice TTS] Synthesizing: '{text[:100]}{'...' if len(text) > 100 else ''}'")
        
        async with self._lock:
            self._speaking["is_speaking"] = True
        
        try:
            if TTS_USE_WEBSOCKET:
                async for frame in self._stream_websocket(text):
                    yield frame
            else:
                async for frame in self._stream_http(text):
                    yield frame
        finally:
            async with self._lock:
                self._speaking["is_speaking"] = False
    
    # -------------------------------------------------------------------------
    # HTTP Streaming Implementation
    # -------------------------------------------------------------------------
    async def _stream_http(self, text: str) -> AsyncGenerator[Frame, None]:
        """
        Stream TTS audio via HTTP with efficient chunking.
        
        Args:
            text: The text to synthesize.
        
        Yields:
            Frame: Audio frames for pipeline transmission.
        """
        try:
            session = await self._ensure_session()
            async with session.post(self.api_url, json={"text": text}) as response:
                if response.status != 200:
                    logger.error(f"❌ [CosyVoice TTS] HTTP error: {response.status}")
                    return
                
                audio_buffer = bytearray()
                
                async for chunk in response.content.iter_chunked(4096):
                    if len(chunk) > 100:
                        audio_buffer.extend(chunk)
                        
                        # Process and yield frames when we have enough data
                        async for frame in self._process_audio_chunk(chunk):
                            yield frame
                
                # Debug: Save audio if enabled
                if TTS_CLIENT_DEBUG_WRITE_AUDIO and audio_buffer:
                    self._save_debug_wav(bytes(audio_buffer))
                    
        except Exception as e:
            logger.error(f"❌ [CosyVoice TTS] HTTP streaming error: {e}")
    
    # -------------------------------------------------------------------------
    # WebSocket Streaming Implementation
    # -------------------------------------------------------------------------
    async def _stream_websocket(self, text: str) -> AsyncGenerator[Frame, None]:
        """
        Stream TTS audio via WebSocket for low-latency delivery.
        
        This method implements efficient audio transmission with:
        - Initial jitter buffering for smooth playback start
        - Real-time pacing to prevent network congestion
        - WebRTC-compatible frame sizing (20ms chunks @ 48kHz)
        
        Args:
            text: The text to synthesize.
        
        Yields:
            Frame: Audio frames for pipeline transmission.
        """
        if not self.api_url:
            logger.error("❌ [CosyVoice TTS] api_url is empty! Check your .env file.")
            return
        
        # Convert HTTP URL to WebSocket URL
        ws_url = self.api_url.replace('http', 'ws').replace('/v1/audio/speech', '/v1/audio/speech/stream')
        
        # Audio buffering state
        jitter_buffer = []
        buffered_samples = 0
        is_buffering = True
        full_session_audio = bytearray() if TTS_CLIENT_DEBUG_WRITE_AUDIO else None
        gen_start = time.time()
        
        logger.debug(f"🔌 [CosyVoice TTS] Connecting to WebSocket: {ws_url}")
        
        try:
            async with websockets.connect(ws_url, open_timeout=5) as ws:
                logger.debug(f"✅ [CosyVoice TTS] WebSocket connected")
                
                # Send synthesis request
                await ws.send(json.dumps({"text": text, "codec": self.codec_name}))
                
                while True:
                    try:
                        msg = await ws.recv()
                        
                        # Handle JSON control messages (completion signal)
                        if isinstance(msg, str):
                            data = json.loads(msg)
                            if data.get("done"):
                                duration = data.get("duration_sec", 0)
                                logger.debug(f"✅ [CosyVoice TTS] Stream complete | Audio: {duration:.2f}s")
                                break
                            continue
                        
                        # Handle binary audio data
                        if full_session_audio is not None:
                            full_session_audio.extend(msg)
                        
                        # Decode audio chunk
                        audio_chunk = self._decoder.decode(msg)
                        if len(audio_chunk) == 0:
                            continue
                        
                        # Initial buffering phase for smooth playback start
                        if is_buffering:
                            jitter_buffer.append(audio_chunk)
                            buffered_samples += len(audio_chunk)
                            
                            # Check if we've buffered enough to start
                            if (buffered_samples * 2) >= JITTER_BUFFER_TARGET_BYTES:
                                logger.debug(f"▶️  [CosyVoice TTS] Buffer ready, starting playback")
                                
                                # Yield buffered chunks with pacing
                                for chunk in jitter_buffer:
                                    async for frame in self._yield_webrtc_frames(chunk):
                                        yield frame
                                
                                jitter_buffer = []
                                is_buffering = False
                        else:
                            # Real-time streaming phase
                            async for frame in self._yield_webrtc_frames(audio_chunk):
                                yield frame
                                
                    except websockets.exceptions.ConnectionClosed:
                        logger.warning("⚠️  [CosyVoice TTS] WebSocket closed unexpectedly")
                        break
                        
        except Exception as e:
            logger.error(f"❌ [CosyVoice TTS] WebSocket error: {e}")
            # Fallback to HTTP
            logger.info("🔄 [CosyVoice TTS] Falling back to HTTP")
            async for frame in self._stream_http(text):
                yield frame
            return
        
        # Flush any remaining buffered audio
        if jitter_buffer:
            logger.debug(f"🧹 [CosyVoice TTS] Flushing {len(jitter_buffer)} remaining chunks")
            for chunk in jitter_buffer:
                async for frame in self._yield_webrtc_frames(chunk):
                    yield frame
        
        # Debug: Save audio if enabled
        if full_session_audio:
            self._save_debug_wav(bytes(full_session_audio))
    
    # -------------------------------------------------------------------------
    # Audio Processing Utilities
    # -------------------------------------------------------------------------
    async def _process_audio_chunk(self, chunk: bytes) -> AsyncGenerator[Frame, None]:
        """
        Process a raw audio chunk and yield WebRTC-compatible frames.
        
        Args:
            chunk: Raw audio bytes from the TTS service.
        
        Yields:
            Frame: WebRTC-compatible audio frames.
        """
        audio_data = self._decoder.decode(chunk)
        if len(audio_data) == 0:
            return
        
        async for frame in self._yield_webrtc_frames(audio_data):
            yield frame
    
    async def _yield_webrtc_frames(
        self, 
        audio_chunk: np.ndarray
    ) -> AsyncGenerator[Frame, None]:
        """
        Resample audio to 48kHz and yield WebRTC-compatible 20ms frames.
        
        This method ensures efficient network transmission by:
        1. Resampling to WebRTC standard 48kHz
        2. Chunking into 20ms frames (960 samples)
        3. Using minimal pacing to prevent buffer overflow
        
        Args:
            audio_chunk: Decoded audio as numpy array.
        
        Yields:
            TTSAudioRawFrame: WebRTC-compatible audio frames.
        """
        source_sr = self._decoder.get_sample_rate()
        
        # Resample to 48kHz for WebRTC compatibility
        num_samples = int(len(audio_chunk) * WEBRTC_SAMPLE_RATE / source_sr)
        # signal.resample returns ndarray when t=None (default)
        resampled_data = signal.resample(audio_chunk, num_samples)
        # Handle both ndarray and tuple return types (scipy can return either)
        if isinstance(resampled_data, np.ndarray):
            resampled = resampled_data.astype(np.int16)
        else:
            # If tuple, extract the first element (the resampled array)
            resampled = np.asarray(resampled_data[0]).astype(np.int16)
        
        # Yield 20ms frames for WebRTC compatibility
        for i in range(0, len(resampled), WEBRTC_SAMPLES_PER_FRAME):
            frame_data = resampled[i:i + WEBRTC_SAMPLES_PER_FRAME]
            
            # Pad final chunk with zeros if needed
            if len(frame_data) < WEBRTC_SAMPLES_PER_FRAME:
                frame_data = np.pad(frame_data, (0, WEBRTC_SAMPLES_PER_FRAME - len(frame_data)))
            
            yield TTSAudioRawFrame(
                audio=frame_data.tobytes(),
                sample_rate=WEBRTC_SAMPLE_RATE,
                num_channels=1
            )
            
            # Minimal pacing to prevent network congestion
            # Using 18ms instead of 20ms keeps us slightly ahead
            await asyncio.sleep(0.018)
        
        # Local playback for debugging
        if self._enable_local_playback:
            await self._player.play_audio(resampled)
    
    # -------------------------------------------------------------------------
    # Debug Utilities
    # -------------------------------------------------------------------------
    def _save_debug_wav(self, raw_bytes: bytes):
        """Save raw audio to WAV file for debugging."""
        if self.codec_name != "pcm":
            return
        try:
            filename = f"client_debug_{int(time.time())}.wav"
            with wave.open(filename, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self._decoder.get_sample_rate())
                wf.writeframes(raw_bytes)
            logger.info(f"💾 [CosyVoice TTS] Debug audio saved: {filename}")
        except Exception as e:
            logger.warning(f"⚠️  [CosyVoice TTS] Failed to save debug WAV: {e}")
