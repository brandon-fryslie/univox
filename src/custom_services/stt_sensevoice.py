# src/custom_services/stt_sense,voice.py
import os
import sys

import threading
import asyncio
import termios
import tty
import select
import logging
import json
import numpy as np
import websockets
from loguru import logger
from typing import Optional

from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    Frame, AudioRawFrame, StartFrame, EndFrame, CancelFrame,
    UserStartedSpeakingFrame, UserStoppedSpeakingFrame,
    TranscriptionFrame, LLMMessagesUpdateFrame
)
# Look for your FrameProcessor import and update it like this:
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

logger = logging.getLogger(__name__)

# STT Config
STT_SERVER_URL = os.getenv("STT_SERVER_URL", "ws://localhost:10000/v1/audio/transcriptions/ws")
STT_SPEECH_THRESHOLD = float(os.getenv("STT_SPEECH_THRESHOLD", "2000.0"))
STT_SILENCE_LIMIT = int(os.getenv("STT_SILENCE_LIMIT", "20"))

class ConversationResetFrame(Frame):
    pass

class SenseVoiceSTTService(FrameProcessor):
    def __init__(self, url: Optional[str] = None, speaking_state: Optional[dict] = None, **kwargs):
        super().__init__(**kwargs)
        
        self.ws_url = url if url else STT_SERVER_URL
        logger.info(f"✅ STT Client Configured: {self.ws_url}")
        
        self.audio_buffer = bytearray()
        self.is_speaking = False
        self.silence_frames = 0
        self.SPEECH_THRESHOLD = STT_SPEECH_THRESHOLD 
        self.SILENCE_LIMIT = STT_SILENCE_LIMIT
        
        self._speaking_state = speaking_state if speaking_state is not None else {}
        self._speaking_lock = None  # Not used in this version
        
        # --- PTT / HEADLESS LOGIC ---
        self.is_headless = os.getenv("HEADLESS_BOT", "false").lower() == "true"
        env_ptt = os.getenv("PUSH_TO_TALK", "false").lower() == "true"

        if self.is_headless:
            self.ptt_enabled = False
            self.is_recording = True # Always Listen
            logger.info("🤖 Headless Mode Detected: PTT Disabled (Always Listening)")
        else:
            self.ptt_enabled = env_ptt
            self.is_recording = not self.ptt_enabled
            if self.ptt_enabled:
                logger.info("⌨️  PTT Enabled: Press SPACE to talk")

        self.stop_event = threading.Event()
        self.flush_requested = False
        self._was_recording = self.is_recording
        self.kb_thread = None

    def _keyboard_listener(self):
        fd = sys.stdin.fileno()
        if not os.isatty(fd): return

        logger.info("\n   ⌨️  PTT READY: Press SPACE to Toggle Mic (Ctrl+C to Quit).\n")
        old_settings = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            while not self.stop_event.is_set():
                if select.select([sys.stdin], [], [], 0.1)[0]:
                    key = sys.stdin.read(1)
                    if key == ' ':
                        self.is_recording = not self.is_recording
                        if self.is_recording:
                            logger.info("\n   [🔴 MIC ACTIVE]")
                        else:
                            logger.info("\n   [🔇 MIC MUTED - FLUSHING]")
                            self.flush_requested = True
                    elif key == '\x03': break
        except Exception as e:
            logger.error(f"Keyboard Error: {e}")
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        frame_type = type(frame).__name__

        # 1. SWALLOW TRANSPORT VAD & STOP SIGNALS
        # We ignore these because we want our Energy VAD to control the timing
        if "VAD" in frame_type or frame_type == "UserStoppedSpeakingFrame":
            logger.info(f"🎬 Captured and disregard {frame_type}.")
            return

        # 2. HANDLE STARTFRAME (Initialization)
        if isinstance(frame, StartFrame):
            logger.info("[SenseVoiceSTT] StartFrame received")
            
            # MUST call super() to set self._started = True
            await super().process_frame(frame, direction)
            
            if self.ptt_enabled and not self.is_headless:
                if not self.kb_thread or not self.kb_thread.is_alive():
                    self.kb_thread = threading.Thread(target=self._keyboard_listener, daemon=True)
                    self.kb_thread.start()
            
            logger.info("🎬 STT: Pipeline initialized and StartFrame forwarded.")
            return

        # 3. HANDLE AUDIO
        if isinstance(frame, AudioRawFrame):
            # Prevent processing if already speaking (interruption handling)
            if self._speaking_state.get("is_speaking", False):
                return
            
            # Handle manual flushes
            if self.flush_requested:
                self.flush_requested = False
                if len(self.audio_buffer) > 0:
                    await self._transcribe_audio_buffer(direction)
                    self.audio_buffer = bytearray()
                    self.is_speaking = False
                return

            # PTT Reset logic
            if self.ptt_enabled and self.is_recording != self._was_recording:
                if self.is_recording:
                    logger.info("🔄 PTT Pressed: Resetting context")
                    # Ensure ConversationResetFrame is imported or use CancelFrame()
                    await self.push_frame(CancelFrame(), direction) 
                self._was_recording = self.is_recording

            if not self.is_recording:
                return 

            # Energy VAD Logic
            data_s16 = np.frombuffer(frame.audio, dtype=np.int16)
            rms = np.sqrt(np.mean(data_s16.astype(np.float32)**2))
            
            if rms > self.SPEECH_THRESHOLD:
                if not self.is_speaking:
                    logger.info("🟢 Energy VAD: Start")
                    self.is_speaking = True
                    await self.push_frame(UserStartedSpeakingFrame(), direction)
                self.silence_frames = 0
                self.audio_buffer.extend(frame.audio)
            elif self.is_speaking:
                self.silence_frames += 1
                self.audio_buffer.extend(frame.audio) 
                if self.silence_frames > self.SILENCE_LIMIT:
                    logger.info(f"🔴 Energy VAD: Stop ({len(self.audio_buffer)} bytes)")
                    self.is_speaking = False
                    
                    # Transcribe pushes the TranscriptionFrame
                    await self._transcribe_audio_buffer(direction)

                    # Push the trigger signal to the Aggregator
                    try:
                        logger.debug("Attempting to trigger LLM via UserStoppedSpeakingFrame...")
                        await self.push_frame(UserStoppedSpeakingFrame(), direction)
                        logger.debug("✅ UserStoppedSpeakingFrame successfully pushed downstream.")
                    except Exception as e:
                        logger.error(f"❌ PIPELINE ERROR during stop trigger: {e}")
                    
                    self.audio_buffer = bytearray()
            return

        # 4. PASSTHROUGH (For all other frames: EndFrame, etc.)
        await super().process_frame(frame, direction)

    async def _transcribe_audio_buffer(self, direction):
        MIN_AUDIO_BYTES = 4000
        if len(self.audio_buffer) < MIN_AUDIO_BYTES: return

        async def _do_transcribe():
            try:
                async with websockets.connect(self.ws_url) as websocket:
                    await websocket.send(self.audio_buffer)
                    response = await websocket.recv()
                    data = json.loads(response)
                    text = data.get("text", "").strip()
                    
                    if text:
                        logger.info(f"🎤 SenseVoice STT Result: '{text}'")
                        # 1. Provide the content. 
                        # Use user_id="user" to match the default Aggregator expectation.
                        await self.push_frame(TranscriptionFrame(text=text, user_id="user", timestamp=""), direction)
                        # 2. Provide the trigger.
                        # This MUST come after the TranscriptionFrame.
                        await self.push_frame(UserStoppedSpeakingFrame(), direction)
                        return
                    
            except Exception as e:
                logger.error(f"❌ SenseVoice STT Error: {e}")
        
        await _do_transcribe()
