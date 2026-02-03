import os
import sys
import threading
import asyncio
import termios
import tty
import select
import numpy as np
import websockets
import json
from typing import Optional
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    TranscriptionFrame, ErrorFrame, AudioRawFrame, StartFrame, Frame,
    UserStartedSpeakingFrame, UserStoppedSpeakingFrame
)
from ..utils import log_print, get_timestamp, INFO, DEBUG, WARNING, ERROR, SUCCESS

# Import resilience patterns
from ..resilience.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError
from ..resilience.bulkhead import Bulkhead, BulkheadFullError

# Load STT settings from environment
STT_SPEECH_THRESHOLD = float(os.getenv("STT_SPEECH_THRESHOLD", "2000.0"))
STT_SILENCE_LIMIT = int(os.getenv("STT_SILENCE_LIMIT", "20"))

# STT Resilience settings
STT_FAILURE_THRESHOLD = int(os.getenv("STT_FAILURE_THRESHOLD", "5"))
STT_RECOVERY_TIMEOUT = float(os.getenv("STT_RECOVERY_TIMEOUT", "30"))
STT_MAX_CONCURRENT = int(os.getenv("STT_MAX_CONCURRENT", "2"))
STT_MAX_QUEUE = int(os.getenv("STT_MAX_QUEUE", "20"))

# Custom frame for conversation reset
class ConversationResetFrame(Frame):
    """Frame to signal a conversation reset (e.g., when PTT button is pressed)."""
    pass


class SenseVoiceSTTService(FrameProcessor):
    def __init__(self, speaking_state: Optional[dict] = None, **kwargs):
        super().__init__(**kwargs)
        
        self.ws_url = "ws://localhost:9000/v1/audio/transcriptions/ws"
        log_print(f"✅ STT Client Configured: {self.ws_url}", SUCCESS)
        
        # Audio Buffers
        self.audio_buffer = bytearray()
        self.is_speaking = False
        self.silence_frames = 0
        self.SPEECH_THRESHOLD = STT_SPEECH_THRESHOLD 
        self.SILENCE_LIMIT = STT_SILENCE_LIMIT
        
        # Shared speaking state for VAD suppression (in-memory lock)
        # This allows TTS to signal STT not to process microphone input
        self._speaking_state = speaking_state if speaking_state is not None else {}
        self._speaking_lock = asyncio.Lock() if speaking_state is not None else None
        
        # PTT State
        self.ptt_enabled = os.getenv("PUSH_TO_TALK", "false").lower() == "true"
        self.is_recording = not self.ptt_enabled 
        self.stop_event = threading.Event()
        self.flush_requested = False
        
        # Track PTT state for reset detection
        self._was_recording = self.is_recording
        
        # Add circuit breaker for STT resilience (from src/resilience/)
        self._circuit_breaker = CircuitBreaker(
            "stt_sensevoice",
            failure_threshold=STT_FAILURE_THRESHOLD,
            recovery_timeout=STT_RECOVERY_TIMEOUT
        )
        
        # Add bulkhead for STT resource isolation (from src/resilience/)
        # Increased queue size to handle rapid VAD cycling
        self._bulkhead = Bulkhead(
            "stt_sensevoice",
            max_concurrent=STT_MAX_CONCURRENT,
            max_queue=STT_MAX_QUEUE
        )

    def _keyboard_listener(self):
        """Listens for SPACE key."""
        log_print("\n   ⌨️  PTT READY: Press SPACE to Toggle Mic (Ctrl+C to Quit).\n", INFO)
        fd = sys.stdin.fileno()
        
        # Check if we are in a real terminal
        if not os.isatty(fd):
            log_print("⚠️  WARNING: Not a TTY. Keyboard input disabled.", WARNING)
            return

        try:
            # Save original terminal settings
            old_settings = termios.tcgetattr(fd)
            tty.setcbreak(fd)
            
            while not self.stop_event.is_set():
                if select.select([sys.stdin], [], [], 0.1)[0]:
                    key = sys.stdin.read(1)
                    if key == ' ':
                        self.is_recording = not self.is_recording
                        if self.is_recording:
                            log_print("\n   [🔴 MIC ACTIVE]", INFO)
                        else:
                            log_print("\n   [🔇 MIC MUTED - FLUSHING]", INFO)
                            self.flush_requested = True
                    elif key == '\x03': # Ctrl+C
                        break
        except Exception as e:
            log_print(f"Keyboard Error: {e}", ERROR)
        finally:
            # Restore terminal settings so your cursor comes back
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)

    async def process_frame(self, frame: Frame, direction):
        # Log frame for debugging
        frame_type = type(frame).__name__
        if not isinstance(frame, AudioRawFrame):  # Don't log every audio frame
            log_print(f"[SenseVoiceSTT] Received frame: {frame_type}", DEBUG)
        
        if isinstance(frame, StartFrame):
            log_print("[SenseVoiceSTT] StartFrame received - initializing STT", INFO)
            if self.ptt_enabled:
                self.kb_thread = threading.Thread(target=self._keyboard_listener, daemon=True)
                self.kb_thread.start()
            await super().process_frame(frame, direction)
            log_print("[SenseVoiceSTT] StartFrame processed, forwarding to next processor", INFO)
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, AudioRawFrame):
            # Check if TTS is speaking (VAD suppression via shared in-memory state)
            if self._speaking_state.get("is_speaking", False):
                return 
            
            # Check flush
            if self.flush_requested:
                self.flush_requested = False
                if len(self.audio_buffer) > 0:
                    await self._transcribe_audio_buffer(direction)
                    self.audio_buffer = bytearray()
                    self.is_speaking = False
                return

            # Detect PTT state change (when button is pressed to start new conversation)
            if self.ptt_enabled and self.is_recording != self._was_recording:
                if self.is_recording:
                    # PTT was just pressed to start recording - signal conversation reset
                    log_print("🔄 PTT Pressed: Resetting conversation context", INFO)
                    await self.push_frame(ConversationResetFrame(), direction)
                self._was_recording = self.is_recording

            if not self.is_recording: return 

            # VAD Logic
            data_s16 = np.frombuffer(frame.audio, dtype=np.int16)
            rms = np.sqrt(np.mean(data_s16.astype(np.float32)**2))
            
            if rms > self.SPEECH_THRESHOLD:
                if not self.is_speaking:
                    log_print("🟢 Energy VAD: Start", INFO)
                    self.is_speaking = True
                    await self.push_frame(UserStartedSpeakingFrame(), direction)
                self.silence_frames = 0
                self.audio_buffer.extend(frame.audio)
            
            elif self.is_speaking:
                self.silence_frames += 1
                self.audio_buffer.extend(frame.audio) 
                if self.silence_frames > self.SILENCE_LIMIT:
                    log_print(f"🔴 Energy VAD: Stop ({len(self.audio_buffer)} bytes)", INFO)
                    self.is_speaking = False
                    await self._transcribe_audio_buffer(direction)
                    await self.push_frame(UserStoppedSpeakingFrame(), direction)
                    self.audio_buffer = bytearray()
        else:
            await super().process_frame(frame, direction)

    async def _transcribe_audio_buffer(self, direction):
        """
        Send buffered audio to SenseVoice STT service for transcription.
        
        Args:
            direction: Frame processing direction for pushing transcription results
        """
        MIN_AUDIO_BYTES = 4000  # ~125ms of audio at 16kHz/16bit/mono
        
        if len(self.audio_buffer) < MIN_AUDIO_BYTES:
            log_print(f"⏭️  Audio buffer too small ({len(self.audio_buffer)} bytes), skipping transcription", INFO)
            return

        audio_duration_ms = len(self.audio_buffer) / 32  # 16kHz * 2 bytes = 32 bytes/ms
        
        async def _do_transcribe():
            try:
                log_print(f"📤 Sending {len(self.audio_buffer)} bytes ({audio_duration_ms:.0f}ms) to SenseVoice STT at {self.ws_url}...", INFO)
                
                async with websockets.connect(self.ws_url) as websocket:
                    await websocket.send(self.audio_buffer)
                    response = await websocket.recv()
                    data = json.loads(response)
                    text = data.get("text", "").strip()
                    confidence = data.get("confidence", 0.0)
                    
                    if text:
                        log_print(f"🎤 SenseVoice STT Result: '{text}' (confidence: {confidence:.2f})", SUCCESS)
                        await self.push_frame(TranscriptionFrame(text, "", ""), direction)
                    else:
                        log_print(f"🗑️  SenseVoice STT returned empty text (buffer: {len(self.audio_buffer)} bytes)", WARNING)
            except ConnectionRefusedError:
                log_print(f"❌ SenseVoice STT Connection Refused: Cannot connect to {self.ws_url}", ERROR)
                log_print("   Troubleshooting:", INFO)
                log_print("   1. Is the STT container running? → docker compose up stt-sensevoice", INFO)
                log_print("   2. Check container logs → docker logs univox-sensevoice", INFO)
                log_print("   3. Verify port mapping → docker compose ps", INFO)
            except websockets.exceptions.InvalidStatusCode as e:
                log_print(f"❌ SenseVoice STT HTTP Error: {e}", ERROR)
                log_print("   The server rejected the WebSocket upgrade request", WARNING)
            except json.JSONDecodeError as e:
                log_print(f"❌ SenseVoice STT Invalid Response: {e}", ERROR)
            except Exception as e:
                log_print(f"❌ SenseVoice STT Error: {type(e).__name__}: {e}", ERROR)
                log_print("   Check docker compose logs for more details", INFO)
        
        # Use bulkhead and circuit breaker for STT resilience (from src/resilience/)
        try:
            await self._bulkhead.execute(_do_transcribe())
        except BulkheadFullError:
            log_print("⚠️  STT Bulkhead queue full, skipping transcription", WARNING)
        except CircuitBreakerOpenError:
            log_print("⚠️  STT Circuit breaker is OPEN, skipping transcription", WARNING)
