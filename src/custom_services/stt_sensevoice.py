# src/custom_services/stt_sensevoice.py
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
from ..utils import log_print, INFO, DEBUG, WARNING, ERROR, SUCCESS
from ..resilience.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError
from ..resilience.bulkhead import Bulkhead, BulkheadFullError

# STT Config
STT_SERVER_URL = os.getenv("STT_SERVER_URL", "ws://localhost:10000/v1/audio/transcriptions/ws")
STT_SPEECH_THRESHOLD = float(os.getenv("STT_SPEECH_THRESHOLD", "2000.0"))
STT_SILENCE_LIMIT = int(os.getenv("STT_SILENCE_LIMIT", "20"))
STT_FAILURE_THRESHOLD = int(os.getenv("STT_FAILURE_THRESHOLD", "5"))
STT_RECOVERY_TIMEOUT = float(os.getenv("STT_RECOVERY_TIMEOUT", "30"))
STT_MAX_CONCURRENT = int(os.getenv("STT_MAX_CONCURRENT", "2"))
STT_MAX_QUEUE = int(os.getenv("STT_MAX_QUEUE", "20"))

class ConversationResetFrame(Frame):
    pass

class SenseVoiceSTTService(FrameProcessor):
    def __init__(self, url: Optional[str] = None, speaking_state: Optional[dict] = None, **kwargs):
        super().__init__(**kwargs)
        
        self.ws_url = url if url else STT_SERVER_URL
        log_print(f"✅ STT Client Configured: {self.ws_url}", SUCCESS)
        
        self.audio_buffer = bytearray()
        self.is_speaking = False
        self.silence_frames = 0
        self.SPEECH_THRESHOLD = STT_SPEECH_THRESHOLD 
        self.SILENCE_LIMIT = STT_SILENCE_LIMIT
        
        self._speaking_state = speaking_state if speaking_state is not None else {}
        self._speaking_lock = asyncio.Lock() if speaking_state is not None else None
        
        # --- PTT / HEADLESS LOGIC ---
        self.is_headless = os.getenv("HEADLESS_BOT", "false").lower() == "true"
        env_ptt = os.getenv("PUSH_TO_TALK", "false").lower() == "true"

        if self.is_headless:
            self.ptt_enabled = False
            self.is_recording = True # Always Listen
            log_print("🤖 Headless Mode Detected: PTT Disabled (Always Listening)", INFO)
        else:
            self.ptt_enabled = env_ptt
            self.is_recording = not self.ptt_enabled
            if self.ptt_enabled:
                log_print("⌨️  PTT Enabled: Press SPACE to talk", INFO)

        self.stop_event = threading.Event()
        self.flush_requested = False
        self._was_recording = self.is_recording
        
        # ✅ FIX: Use keyword arguments to prevent positional errors
        self._circuit_breaker = CircuitBreaker(
            name="stt_sensevoice", 
            failure_threshold=STT_FAILURE_THRESHOLD, 
            recovery_timeout=STT_RECOVERY_TIMEOUT
        )
        self._bulkhead = Bulkhead(
            name="stt_sensevoice", 
            max_concurrent=STT_MAX_CONCURRENT, 
            max_queue=STT_MAX_QUEUE
        )

    def _keyboard_listener(self):
        fd = sys.stdin.fileno()
        if not os.isatty(fd): return

        log_print("\n   ⌨️  PTT READY: Press SPACE to Toggle Mic (Ctrl+C to Quit).\n", INFO)
        old_settings = termios.tcgetattr(fd)
        try:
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
                    elif key == '\x03': break
        except Exception as e:
            log_print(f"Keyboard Error: {e}", ERROR)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)

    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            log_print("[SenseVoiceSTT] StartFrame received", INFO)
            if self.ptt_enabled and not self.is_headless:
                self.kb_thread = threading.Thread(target=self._keyboard_listener, daemon=True)
                self.kb_thread.start()
            
            await super().process_frame(frame, direction)
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, AudioRawFrame):
            if self._speaking_state.get("is_speaking", False): return 
            
            if self.flush_requested:
                self.flush_requested = False
                if len(self.audio_buffer) > 0:
                    await self._transcribe_audio_buffer(direction)
                    self.audio_buffer = bytearray()
                    self.is_speaking = False
                return

            if self.ptt_enabled and self.is_recording != self._was_recording:
                if self.is_recording:
                    log_print("🔄 PTT Pressed: Resetting context", INFO)
                    await self.push_frame(ConversationResetFrame(), direction)
                self._was_recording = self.is_recording

            if not self.is_recording: return 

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
        MIN_AUDIO_BYTES = 4000
        if len(self.audio_buffer) < MIN_AUDIO_BYTES: return

        async def _do_transcribe():
            try:
                # Circuit Breaker Check
                if not self._circuit_breaker.allow_request():
                    raise CircuitBreakerOpenError("Circuit Breaker is OPEN")

                async with websockets.connect(self.ws_url) as websocket:
                    await websocket.send(self.audio_buffer)
                    response = await websocket.recv()
                    data = json.loads(response)
                    text = data.get("text", "").strip()
                    
                    self._circuit_breaker.record_success()
                    
                    if text:
                        log_print(f"🎤 SenseVoice STT Result: '{text}'", SUCCESS)
                        await self.push_frame(TranscriptionFrame(text, "", ""), direction)
            except Exception as e:
                self._circuit_breaker.record_failure()
                log_print(f"❌ SenseVoice STT Error: {e}", ERROR)
        
        try:
            await self._bulkhead.execute(_do_transcribe())
        except (BulkheadFullError, CircuitBreakerOpenError) as e:
            log_print(f"⚠️ STT Resilience Rejection: {e}", WARNING)