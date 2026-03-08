import time
import json
import audioop
from loguru import logger
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import Frame, TTSAudioRawFrame

class AudioDiagnosticsProcessor(FrameProcessor):
    def __init__(self, transport, emit_interval_sec=1.0):
        super().__init__()
        self.transport = transport
        self.emit_interval_sec = emit_interval_sec
        self.last_emit_time = time.time()
        self.frames_processed = 0
        self.clipping_events = 0
        self.total_audio_frames = 0

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, TTSAudioRawFrame):
            self.frames_processed += 1
            self.total_audio_frames += 1
            
            try:
                # 16-bit PCM has a max amplitude of 32767. 
                # We flag clipping if the wave exceeds 32000.
                peak = audioop.max(frame.audio, 2)
                if peak >= 32000:
                    self.clipping_events += 1
            except Exception:
                pass

        current_time = time.time()
        if current_time - self.last_emit_time >= self.emit_interval_sec:
            await self._emit_telemetry()
            self.last_emit_time = current_time
            self.frames_processed = 0
            self.clipping_events = 0
            self.total_audio_frames = 0

        await self.push_frame(frame, direction)

    async def _emit_telemetry(self):
        clipping_ratio = 0.0
        if self.total_audio_frames > 0:
            clipping_ratio = (self.clipping_events / self.total_audio_frames) * 100
            
        payload = json.dumps({
            "type": "telemetry",
            "source": "backend_audio",
            "timestamp": int(time.time() * 1000),
            "metrics": {
                "clipping_ratio": clipping_ratio,
                "frames_processed": self.frames_processed
            }
        })
        
        # ⚡ FIX: Consolidate logs. Only print to the terminal when the bot is actually speaking.
        if self.frames_processed > 0:
            logger.info(f"📉 [Audio Diagnostics] Clipping: {clipping_ratio:.2f}% | Frames: {self.frames_processed}")
        
        if hasattr(self.transport, "_client") and self.transport._client and self.transport._client.room:
            try:
                await self.transport._client.room.local_participant.publish_data(
                    payload.encode('utf-8'), reliable=True
                )
            except Exception:
                pass