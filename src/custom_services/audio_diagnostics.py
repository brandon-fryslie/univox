import os
import time
import wave
import json
import numpy as np
from datetime import datetime
from loguru import logger

from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import (
    Frame,
    TTSAudioRawFrame,
    LLMFullResponseStartFrame,
    LLMFullResponseEndFrame
)

class AudioDiagnosticsProcessor(FrameProcessor):
    def __init__(self, transport, output_dir: str = "diagnostics", emit_interval_sec: float = 1.0):
        super().__init__()
        self.transport = transport
        self.emit_interval = emit_interval_sec
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)
        self._reset_turn_stats()

    def _reset_turn_stats(self):
        self.in_turn = False
        self.total_frames = 0
        self.clipped_frames = 0
        self.interval_frames = 0
        self.interval_clipped = 0
        self.last_emit_time = time.time()
        self.audio_buffer = bytearray()
        self.current_sample_rate = 48000

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        
        if isinstance(frame, LLMFullResponseStartFrame):
            self._reset_turn_stats()
            self.in_turn = True
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, TTSAudioRawFrame) and direction == FrameDirection.DOWNSTREAM:
            self.in_turn = True
            self.total_frames += 1
            self.interval_frames += 1
            self.audio_buffer.extend(frame.audio)
            
            if frame.sample_rate == 48000:
                self.current_sample_rate = 48000

            # Acoustic Math
            audio_data = np.frombuffer(frame.audio, dtype=np.int16)
            if len(audio_data) > 0:
                clip_ratio = np.sum(np.abs(audio_data) >= 32700) / len(audio_data)
                if clip_ratio > 0.02:
                    self.clipped_frames += 1
                    self.interval_clipped += 1

            # ⚡ BATCH EMITTER: Broadcast to LiveKit every 1.0 second
            current_time = time.time()
            if current_time - self.last_emit_time >= self.emit_interval:
                await self._emit_telemetry(current_time)
                self.last_emit_time = current_time
                self.interval_frames = 0
                self.interval_clipped = 0

            await self.push_frame(frame, direction)
            return

        if isinstance(frame, LLMFullResponseEndFrame):
            if self.in_turn and self.total_frames > 0:
                self._generate_report()
            self._reset_turn_stats()
            await self.push_frame(frame, direction)
            return
            
        await self.push_frame(frame, direction)

    async def _emit_telemetry(self, current_time: float):
        """Pipes the raw diagnostics data directly to the Next.js frontend via LiveKit."""
        if self.interval_frames == 0:
            return
            
        clip_pct = (self.interval_clipped / self.interval_frames) * 100
        
        payload = json.dumps({
            "type": "telemetry",
            "source": "backend_audio",
            "timestamp": int(current_time * 1000),
            "metrics": {
                "clipping_ratio": clip_pct,
                "frames_processed": self.interval_frames
            }
        })
        
        try:
            # Send using reliable=False (UDP mode)
            if hasattr(self.transport, "_client") and self.transport._client.room:
                logger.info(f"📡 [Telemetry] Broadcasting: {payload}") # ⚡ ADD THIS
                await self.transport._client.room.local_participant.publish_data(
                    payload.encode('utf-8'),
                    reliable=False
                )
            else:
                logger.warning("⚠️ [Telemetry] Transport or room not ready!") # ⚡ ADD THIS
        except Exception as e:
            logger.warning(f"⚠️ [Diagnostics] Failed to pipe telemetry: {e}")

    def _generate_report(self):
        # (Keep your existing _generate_report logic here for the WAV/MD files)
        pass