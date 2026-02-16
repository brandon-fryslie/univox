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
        super().__init__(**kwargs)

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
        self._speaking_state = speaking_state if speaking_state is not None else {}
        self._speaking_lock = None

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
            - AudioRawFrame: Process audio with energy-based VAD
        
        Args:
            frame: The incoming frame to process.
            direction: The direction of frame flow in the pipeline.
        """
        frame_type = type(frame).__name__

        # Handle pipeline start
        if isinstance(frame, StartFrame):
            await self._handle_start_frame(frame, direction)

        # Handle audio frames with energy-based VAD
        elif isinstance(frame, AudioRawFrame):
            await self._handle_audio_frame(frame, direction)

        # Pass frame to parent class for standard processing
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
        """
        Process audio frames with energy-based Voice Activity Detection.
        
        This method:
            1. Calculates RMS energy of the audio frame
            2. Detects speech start when energy exceeds threshold
            3. Detects speech end after silence limit is reached
            4. Triggers transcription when speech ends
        
        Args:
            frame: The AudioRawFrame containing audio data.
            direction: The frame direction.
        """
        # Calculate RMS energy for VAD
        data_s16 = np.frombuffer(frame.audio, dtype=np.int16)
        rms = np.sqrt(np.mean(data_s16.astype(np.float32) ** 2))

        # Speech detected (energy above threshold)
        if rms > self.SPEECH_THRESHOLD:
            await self._handle_speech_detected(frame, direction)

        # Silence detected while speaking
        elif self.is_speaking:
            await self._handle_silence_during_speech(frame, direction)

    async def _handle_speech_detected(self, frame: AudioRawFrame, direction: FrameDirection) -> None:
        """
        Handle speech detection event with barge-in support.
        
        When speech is detected while the assistant is currently speaking,
        this will send an InterruptionFrame to stop the current TTS playback.
        
        Args:
            frame: The audio frame containing speech.
            direction: The frame direction.
        """
        if not self.is_speaking:
            logger.debug("🟢 [SenseVoice] VAD → Speech started")
            self.is_speaking = True
            
            # Check if barge-in is enabled and assistant is currently speaking
            enable_barge_in = os.getenv("TTS_ENABLE_BARGE_IN", "true").lower() == "true"
            is_assistant_speaking = False
            if self._speaking_state:
                is_assistant_speaking = self._speaking_state.get("is_speaking", False)
            
            if enable_barge_in and is_assistant_speaking:
                logger.info("🔴 [SenseVoice] Barge-in detected - interrupting assistant")
                await self.push_frame(InterruptionFrame(), direction)
            
            await self.push_frame(UserStartedSpeakingFrame(), direction)

        self.silence_frames = 0
        self.audio_buffer.extend(frame.audio)

    async def _handle_silence_during_speech(self, frame: AudioRawFrame, direction: FrameDirection) -> None:
        """
        Handle silence detected during active speech.
        
        Args:
            frame: The audio frame containing silence.
            direction: The frame direction.
        """
        self.silence_frames += 1
        self.audio_buffer.extend(frame.audio)

        # Check if silence limit exceeded
        if self.silence_frames > self.SILENCE_LIMIT:
            buffer_size = len(self.audio_buffer)
            logger.debug(f"🔴 [SenseVoice] VAD → Speech ended ({buffer_size} bytes)")
            self.is_speaking = False

            # Signal speech end and transcribe
            await self.push_frame(UserStoppedSpeakingFrame(), direction)
            await self._transcribe_audio_buffer(direction)

            # Reset buffer for next utterance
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
            logger.debug(f"🔇 [SenseVoice] Audio too short ({len(self.audio_buffer)} bytes), skipping")
            return

        try:
            async with websockets.connect(self.ws_url) as websocket:
                await websocket.send(self.audio_buffer)
                response = await websocket.recv()
                data = json.loads(response)
                text = data.get("text", "").strip()

                if text:
                    logger.info(f"🎤 [SenseVoice] Transcribed: \"{text}\"")
                    await self.push_frame(
                        TranscriptionFrame(text=text, user_id="user", timestamp=""),
                        direction
                    )
                else:
                    logger.debug("🔇 [SenseVoice] No speech detected in audio")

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
