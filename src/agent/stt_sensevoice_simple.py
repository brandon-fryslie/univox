import asyncio
import os
import json
from loguru import logger
import time
import websockets
import aiohttp
import numpy as np
from websockets.protocol import State
from typing import Any, AsyncGenerator, Optional
from pipecat.services.stt_service import STTService
from pipecat.processors.frame_processor import FrameDirection
from typing import Optional
from pipecat.frames.frames import (
    Frame,
    StartFrame,
    StopFrame,
    AudioRawFrame,
    UserAudioRawFrame,
    TranscriptionFrame,
    TextFrame,
    CancelFrame,
    InterruptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    LLMMessagesFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame
)

# STT Config
STT_SERVER_URL = os.getenv("STT_LOCAL_SERVER_URL", "ws://localhost:9000/v1/audio/transcriptions/ws")
STT_SPEECH_THRESHOLD = float(os.getenv("STT_SPEECH_THRESHOLD", "2000.0"))
STT_SILENCE_LIMIT = int(os.getenv("STT_SILENCE_LIMIT", "20"))

class SenseVoiceSTTService(STTService):
    def __init__(
            self, 
            url: Optional[str] = None,
            speaking_state: Optional[dict] = None,
            **kwargs
        ):
        # 1. Initialize the base STTService
        super().__init__(**kwargs)
        self.ws_url = url if url else STT_SERVER_URL
        logger.info(f"✅ STT Client Configured: {self.ws_url}")
        
        self.audio_buffer = bytearray()
        self.is_speaking = False
        self.silence_frames = 0
        self.SPEECH_THRESHOLD = STT_SPEECH_THRESHOLD 
        self.SILENCE_LIMIT = STT_SILENCE_LIMIT
        
        self._speaking_state = speaking_state if speaking_state != None else {}
        self._speaking_lock = None  # Not used in this version

        self.stop_event = asyncio.Event()
        self.kb_thread = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        # HANDLE AUDIO
        if isinstance(frame, AudioRawFrame):
            # Prevent processing if already speaking (interruption handling)
            # set from the agent_simple.py
            if self._speaking_state.get("is_speaking", False):
                pass
            
            # Energy VAD Logic
            data_s16 = np.frombuffer(frame.audio, dtype=np.int16)
            rms = np.sqrt(np.mean(data_s16.astype(np.float32)**2))
            
            if rms > self.SPEECH_THRESHOLD:
                if not self.is_speaking:
                    logger.info("🟢 >>>>>>>>>>>>>>>>>>Energy VAD: Start")
                    self.is_speaking = True
                    try:
                        await self.push_frame(UserStartedSpeakingFrame(), direction)
                        logger.info("🟢 >>>>>>>>>>>>>>>>>>UserStartedSpeakingFrame pushed to downstream.")
                    except Exception as e:
                        logger.error(f"❌ PIPELINE ERROR during stop trigger: {e}")
                self.silence_frames = 0
                self.audio_buffer.extend(frame.audio)
            elif self.is_speaking:
                self.silence_frames += 1
                self.audio_buffer.extend(frame.audio) 
                if self.silence_frames > self.SILENCE_LIMIT:
                    logger.info(f"🔴 >>>>>>>>>>>>>>>>>>Energy VAD: Stop ({len(self.audio_buffer)} bytes)")
                    self.is_speaking = False
                    # Push the trigger signal to the Aggregator

                    try:
                        await self.push_frame(UserStoppedSpeakingFrame(), direction)
                        logger.info("🟢 >>>>>>>>>>>>>>>>>>UserStoppedSpeakingFrame pushed to downstream.")
                    except Exception as e:
                        logger.error(f"❌ PIPELINE ERROR during stop trigger: {e}")

                    # Transcribe pushes the TranscriptionFrame
                    await self._transcribe_audio_buffer(direction)
                    self.audio_buffer = bytearray()

        # Let the base class do its job (muting, state, etc.)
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
                        #await self.push_frame(UserStoppedSpeakingFrame(), direction)
                        return
                    
            except Exception as e:
                logger.error(f"❌ SenseVoice STT Error: {e}")
        await _do_transcribe()


    async def run_stt(self, audio: bytes):
        # 3. 🟢 REQUIRED: You must implement this to yield transcription frames
        # This is where your actual AI logic lives
        yield