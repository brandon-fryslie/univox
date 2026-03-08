import json
import time
from loguru import logger
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import Frame, TextFrame, TTSAudioRawFrame, LLMFullResponseEndFrame

class HallucinationDetector(FrameProcessor):
    def __init__(self, transport):
        super().__init__()
        self.transport = transport
        self.word_count = 0
        self.audio_sec = 0.0
        self.total_hallucinations = 0
        self.request_count = 0

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        # 1. Pass everything downstream immediately
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)

        if direction != FrameDirection.DOWNSTREAM:
            return

        # 2. Track the LLM generated words
        if isinstance(frame, TextFrame):
            self.word_count += len(frame.text.split())

        # 3. Track the TTS generated audio duration
        elif isinstance(frame, TTSAudioRawFrame):
            duration = len(frame.audio) / (frame.sample_rate * 2)
            self.audio_sec += duration

        # 4. End of Request Evaluation & Logging
        elif isinstance(frame, LLMFullResponseEndFrame):
            self.request_count += 1
            expected_sec = 0.0
            is_hallucinated = False

            if self.word_count > 0:
                expected_sec = self.word_count / 2.5 # Average speaking rate: 150 WPM
                if self.audio_sec > (expected_sec * 1.8): 
                    self.total_hallucinations += 1
                    is_hallucinated = True
                    await self._emit_telemetry()
            
            # ⚡ STATISTICAL LOG: Prints the final metrics for the completed turn
            logger.info(
                f"📊 [Stats | Request {self.request_count}] "
                f"Words: {self.word_count} | "
                f"Expected Audio: {expected_sec:.2f}s | "
                f"Actual Audio: {self.audio_sec:.2f}s | "
                f"Hallucination: {is_hallucinated} | "
                f"Total Cumulative: {self.total_hallucinations}"
            )
            
            # Reset for next turn
            self.word_count = 0
            self.audio_sec = 0.0

    async def _emit_telemetry(self):
        payload = json.dumps({
            "type": "telemetry_hallucination",
            "timestamp": int(time.time() * 1000),
            "total_hallucinations": self.total_hallucinations
        })
        if hasattr(self.transport, "_client") and self.transport._client.room:
            await self.transport._client.room.local_participant.publish_data(
                payload.encode('utf-8'), reliable=True
            )