"""
SenseVoice STT Service Module

This module provides a Speech-to-Text service using the SenseVoice model
via WebSocket connection. It includes energy-based VAD (Voice Activity Detection)
and Push-to-Talk (PTT) support for interactive sessions.

Features:
    - WebSocket-based communication with SenseVoice STT server
    - Energy-based Voice Activity Detection (VAD)
    - Push-to-Talk (PTT) mode for non-headless environments
    - Headless mode for production deployments
"""

# =============================================================================
# Standard Library Imports
# =============================================================================
import asyncio
import json
import os
import select
import sys
import termios
import threading
import time
import tty

# =============================================================================
# Third-Party Imports
# =============================================================================
import aiohttp
import numpy as np
from dotenv import load_dotenv
from loguru import logger
from typing import Any, AsyncGenerator, Optional
import websockets
from websockets.protocol import State

# =============================================================================
# Pipecat Framework Imports
# =============================================================================
from pipecat.frames.frames import (
    AudioRawFrame,
    CancelFrame,
    Frame,
    InterruptionFrame,
    LLMMessagesFrame,
    StartFrame,
    StopFrame,
    TextFrame,
    TranscriptionFrame,
    UserAudioRawFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.stt_service import STTService

# =============================================================================
# Environment Configuration
# =============================================================================
load_dotenv()

# =============================================================================
# Constants & Configuration
# =============================================================================
STT_SPEECH_THRESHOLD = float(os.getenv("STT_SPEECH_THRESHOLD", "2000.0"))
STT_SILENCE_LIMIT = int(os.getenv("STT_SILENCE_LIMIT", "20"))
STT_MIN_AUDIO_BYTES = 4000
STT_DEFAULT_WS_URL = "ws://localhost:9090/v1/audio/transcriptions/ws"


# =============================================================================
# SenseVoice STT Service Class
# =============================================================================
class SenseVoiceSTTService(STTService):
    """
    Speech-to-Text service using SenseVoice model via WebSocket.
    
    This service processes audio frames, detects speech using energy-based VAD,
    and transcribes audio through a WebSocket connection to the SenseVoice server.
    
    Attributes:
        ws_url: WebSocket URL for the STT server.
        audio_buffer: Buffer for accumulating audio data.
        is_speaking: Current speaking state based on VAD.
        ptt_enabled: Whether Push-to-Talk mode is active.
        is_headless: Whether running in headless mode.
    
    Example:
        >>> stt = SenseVoiceSTTService(url="ws://localhost:9090/v1/audio/transcriptions/ws")
        >>> # Use in a Pipecat pipeline
    """

    # -------------------------------------------------------------------------
    # Initialization
    # -------------------------------------------------------------------------
    def __init__(
        self,
        url: Optional[str] = None,
        speaking_state: Optional[dict] = None,
        **kwargs
    ):
        """
        Initialize the SenseVoice STT service.
        
        Args:
            url: WebSocket URL for the STT server. Defaults to STT_DEFAULT_WS_URL.
            speaking_state: Optional dictionary for tracking speaking state.
            **kwargs: Additional arguments passed to the parent STTService.
        """
        super().__init__(
            # ... your existing params ...
            **kwargs
        )
        
        # ⚡ SURGICAL FIX: Directly mutate the Pipecat settings object to clear NOT_GIVEN sentinels
        if hasattr(self, "_settings"):
            self._settings.model = None
            self._settings.language = None

        # WebSocket configuration
        self.ws_url = url if url else STT_DEFAULT_WS_URL
        logger.info(f"🎙️  [SenseVoice] Service initialized → {self.ws_url}")

        # Audio processing state
        self.audio_buffer = bytearray()
        self.is_speaking = False
        self.silence_frames = 0
        self.SPEECH_THRESHOLD = STT_SPEECH_THRESHOLD
        self.SILENCE_LIMIT = STT_SILENCE_LIMIT

        # Speaking state management
        self._speaking_state = speaking_state if speaking_state != None else {}
        self._speaking_lock = None
        
        # ⚡ SURGICAL FIX: Pre-speech buffer to capture the first 500ms of words BEFORE VAD triggers
        self._pre_speech_buffer = bytearray()
        # 16000 Hz * 2 bytes (16-bit) * 0.5 seconds = 16000 bytes
        self._pre_speech_max_bytes = 16000

        # Push-to-Talk / Headless configuration
        self._configure_ptt_mode()

        # Threading and control
        self.stop_event = threading.Event()
        self.flush_requested = False
        self._was_recording = self.is_recording
        self.kb_thread = None

    def _configure_ptt_mode(self) -> None:
        """
        Configure Push-to-Talk (PTT) mode based on environment variables.
        
        In headless mode, PTT is disabled and the service always listens.
        In non-headless mode, PTT can be enabled via environment variable.
        """
        self.is_headless = os.getenv("HEADLESS_BOT", "false").lower() == "true"
        env_ptt = os.getenv("PUSH_TO_TALK", "false").lower() == "true"

        if self.is_headless:
            self.ptt_enabled = False
            self.is_recording = True
            logger.info("🤖  [SenseVoice] Headless mode → Always listening")
        else:
            self.ptt_enabled = env_ptt
            self.is_recording = not self.ptt_enabled
            if self.ptt_enabled:
                logger.info("⌨️  [SenseVoice] PTT mode → Press SPACE to talk")

    # -------------------------------------------------------------------------
    # Keyboard Input Handling (PTT Mode)
    # -------------------------------------------------------------------------
    def _keyboard_listener(self) -> None:
        """
        Listen for keyboard input to toggle recording in PTT mode.
        
        SPACE: Toggle microphone on/off
        Ctrl+C: Exit the listener
        """
        fd = sys.stdin.fileno()
        if not os.isatty(fd):
            logger.debug("🔇  [SenseVoice] Non-TTY detected, skipping keyboard listener")
            return

        logger.info("⌨️  [SenseVoice] PTT Ready → SPACE to toggle mic, Ctrl+C to quit")
        old_settings = termios.tcgetattr(fd)

        try:
            tty.setcbreak(fd)
            while not self.stop_event.is_set():
                if select.select([sys.stdin], [], [], 0.1)[0]:
                    key = sys.stdin.read(1)
                    self._handle_key_press(key)
        except Exception as e:
            logger.error(f"❌ [SenseVoice] Keyboard error: {e}")
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)

    def _handle_key_press(self, key: str) -> None:
        """
        Handle a single key press event.
        
        Args:
            key: The pressed key character.
        """
        if key == ' ':
            self.is_recording = not self.is_recording
            if self.is_recording:
                logger.info("🔴 [SenseVoice] Mic ACTIVE")
            else:
                logger.info("🔇 [SenseVoice] Mic MUTED → Flushing buffer")
                self.flush_requested = True
        elif key == '\x03':  # Ctrl+C
            logger.info("⏹️  [SenseVoice] Exit signal received")

    # -------------------------------------------------------------------------
    # Frame Processing
    # -------------------------------------------------------------------------
    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        """
        Process incoming frames from the pipeline.
        
        This method handles:
            - StartFrame: Initialize keyboard listener for PTT mode
            - AudioRawFrame: Process audio using external VAD events
            - UserStartedSpeakingFrame: Trigger recording start
            - UserStoppedSpeakingFrame: Trigger recording stop & transcribe
        
        Args:
            frame: The incoming frame to process.
            direction: The direction of frame flow in the pipeline.
        """
        # 🟢 DEBUG LOGGING: Identify EXACT frame types passing through
        if not isinstance(frame, AudioRawFrame):
            logger.debug(f"🔎 [SenseVoice] Processing frame: {type(frame).__name__}")

        # Handle pipeline start
        if isinstance(frame, StartFrame):
            await self._handle_start_frame(frame, direction)

        # Handle audio frames (buffer if speaking)
        elif isinstance(frame, AudioRawFrame):
            await self._handle_audio_frame(frame, direction)
        
        # 🟢 FIX: Handle BOTH standard and VAD-specific start frames
        elif isinstance(frame, (UserStartedSpeakingFrame, VADUserStartedSpeakingFrame)):
            await self._handle_user_started_speaking(frame, direction)
            
        # 🟢 FIX: Handle BOTH standard and VAD-specific stop frames
        elif isinstance(frame, (UserStoppedSpeakingFrame, VADUserStoppedSpeakingFrame)):
            await self._handle_user_stopped_speaking(frame, direction)

        # ⚡ CRITICAL FIX: Bypass the parent class for audio and VAD frames.
        # This prevents Pipecat's base class from running a parallel, broken STT buffer
        # that causes the 270-second ghost metrics and the un-awaited coroutine leaks.
        if isinstance(frame, (AudioRawFrame, UserStartedSpeakingFrame, VADUserStartedSpeakingFrame, UserStoppedSpeakingFrame, VADUserStoppedSpeakingFrame)):
            await self.push_frame(frame, direction)
        else:
            await super().process_frame(frame, direction)

    async def _handle_start_frame(self, frame: StartFrame, direction: FrameDirection) -> None:
        """
        Handle StartFrame to initialize the pipeline.
        
        Args:
            frame: The StartFrame instance.
            direction: The frame direction.
        """
        logger.info("🎬 [SenseVoice] Pipeline started")
        if self.ptt_enabled and not self.is_headless:
            if not self.kb_thread or not self.kb_thread.is_alive():
                self.kb_thread = threading.Thread(
                    target=self._keyboard_listener,
                    daemon=True
                )
                self.kb_thread.start()

    async def _handle_audio_frame(self, frame: AudioRawFrame, direction: FrameDirection) -> None:
        """Process audio frames based on VAD state."""
        if self.is_speaking:
            self.audio_buffer.extend(frame.audio)
        else:
            # ⚡ SURGICAL FIX: Rolling buffer to catch words spoken *just before* VAD triggered
            self._pre_speech_buffer.extend(frame.audio)
            if len(self._pre_speech_buffer) > self._pre_speech_max_bytes:
                self._pre_speech_buffer = self._pre_speech_buffer[-self._pre_speech_max_bytes:]

    async def _handle_user_started_speaking(self, frame: Frame, direction: FrameDirection) -> None:
        """Handle UserStartedSpeakingFrame triggered by Silero VAD."""
        logger.info(f"🟢 [SenseVoice] VAD → Speech started (Type: {type(frame).__name__})")
        self.is_speaking = True
        
        # ⚡ SURGICAL FIX: Prepend the rolling buffer so we don't drop the first word/syllable
        self.audio_buffer = bytearray(self._pre_speech_buffer)
        self._pre_speech_buffer.clear()
        
        # Barge-in logic
        enable_barge_in = os.getenv("TTS_ENABLE_BARGE_IN", "true").lower() == "true"
        is_assistant_speaking = False
        if self._speaking_state:
            is_assistant_speaking = self._speaking_state.get("is_speaking", False)
        
        if enable_barge_in and is_assistant_speaking:
            logger.info("🔴 [SenseVoice] Barge-in detected - interrupting assistant")
            await self.push_frame(InterruptionFrame(), direction)

    async def _handle_user_stopped_speaking(self, frame: Frame, direction: FrameDirection) -> None:
        """
        Handle UserStoppedSpeakingFrame triggered by Silero VAD.
        
        Sets state to not speaking and triggers transcription.
        """
        # 16000Hz * 2 bytes (16-bit) = 32 bytes per millisecond
        buffer_ms = len(self.audio_buffer) / 32
        logger.info(f"🔴 [SenseVoice] VAD → Speech ended (Type: {type(frame).__name__}). Buffer: {len(self.audio_buffer)} bytes ({buffer_ms:.0f}ms)")
        self.is_speaking = False
        
        # 🟢 CRITICAL OPTIMIZATION:
        # Push the stop frame downstream IMMEDIATELY to notify InputManager that the turn ended.
        # This prevents InputManager from waiting 5 seconds for a timeout.
        # We synthesize a standard UserStoppedSpeakingFrame so InputManager definitely recognizes it.
        await self.push_frame(UserStoppedSpeakingFrame(), direction)
        logger.info("⚡ [SenseVoice] Pushed UserStoppedSpeakingFrame immediately")
        
        # Then start transcription (which is async and might take 200-500ms)
        await self._transcribe_audio_buffer(direction)
        self.audio_buffer = bytearray()

    # -------------------------------------------------------------------------
    # Transcription
    # -------------------------------------------------------------------------
    async def _transcribe_audio_buffer(self, direction: FrameDirection) -> None:
        """
        Send the audio buffer to the STT server for transcription.
        
        This method connects to the WebSocket server, sends the audio data,
        and pushes a TranscriptionFrame with the result.
        
        Args:
            direction: The frame direction for pushing results.
        """
        if len(self.audio_buffer) < STT_MIN_AUDIO_BYTES:
            logger.info(f"🔇 [SenseVoice] Audio too short ({len(self.audio_buffer)} bytes < {STT_MIN_AUDIO_BYTES}), skipping")
            return

        logger.info(f"🎤 [SenseVoice] Connecting to STT ({len(self.audio_buffer)} bytes)...")
        
        try:
            # ⚡ METRICS FIX: Start the official TTFB clock right before network I/O
            if hasattr(self, 'start_ttfb_metrics'):
                await self.start_ttfb_metrics()

            # Added timeouts to prevent hangs
            async with websockets.connect(self.ws_url, open_timeout=2.0, close_timeout=2.0) as websocket:
                logger.info(f"✅ [SenseVoice] Connected. Sending audio...")
                await websocket.send(self.audio_buffer)
                response = await asyncio.wait_for(websocket.recv(), timeout=5.0)
                
                # ⚡ METRICS FIX: Stop the TTFB clock the exact millisecond the payload arrives
                if hasattr(self, 'stop_ttfb_metrics'):
                    await self.stop_ttfb_metrics()
                    
                data = json.loads(response)
                text = data.get("text", "").strip()

                if text:
                    logger.info(f"🎤 [SenseVoice] Transcribed: \"{text}\"")
                    await self.push_frame(
                        TranscriptionFrame(text=text, user_id="user", timestamp=""),
                        direction
                    )
                else:
                    logger.info("🔇 [SenseVoice] STT returned empty text")

        except asyncio.TimeoutError:
            logger.error("❌ [SenseVoice] Transcription timed out (backend slow/unreachable)")
        except Exception as e:
            logger.error(f"❌ [SenseVoice] Transcription failed: {e}")

    # -------------------------------------------------------------------------
    # Abstract Method Implementation
    # -------------------------------------------------------------------------
    async def run_stt(self, audio: bytes):  # type: ignore
        """
        Run STT on audio data (abstract method implementation).
        
        This method is required by the parent STTService class but is not
        used in this implementation, as transcription is handled via
        _transcribe_audio_buffer().
        
        Args:
            audio: Audio bytes to transcribe.
        
        Yields:
            Nothing (transcription handled elsewhere).
        """
        yield