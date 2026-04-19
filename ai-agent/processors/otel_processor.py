import time
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import (
    Frame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    AudioRawFrame,
    InterruptionFrame,
    BotStartedSpeakingFrame
)

tracer = trace.get_tracer(__name__)

class OTelState:
    def __init__(self):
        self.current_span = None
        self.turn_start_time: float = 0.0
        self.is_generating: bool = False

shared_otel_state = OTelState()

class OTelStartProcessor(FrameProcessor):
    """Placed at the TOP of the pipeline to catch transcription events."""
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        # Bulletproof Start: When STT completes transcription
        if isinstance(frame, TranscriptionFrame) and direction == FrameDirection.DOWNSTREAM:
            if shared_otel_state.current_span:
                shared_otel_state.current_span.end()
            
            shared_otel_state.current_span = tracer.start_span("user_turn")
            shared_otel_state.current_span.set_attribute("event", "transcription_complete")
            shared_otel_state.turn_start_time = time.time()
            shared_otel_state.is_generating = True

        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)


class OTelEndProcessor(FrameProcessor):
    """Placed at the BOTTOM of the pipeline to catch actual generated audio."""
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        # ⚡ STRICT FIX: Only stop the timer on actual DOWNSTREAM audio bytes
        if isinstance(frame, (TTSAudioRawFrame, AudioRawFrame)) and direction == FrameDirection.DOWNSTREAM and shared_otel_state.is_generating:
            if shared_otel_state.current_span:
                ttfb = (time.time() - shared_otel_state.turn_start_time) * 1000
                shared_otel_state.current_span.set_attribute("metrics.ttfb_ms", ttfb)
                shared_otel_state.current_span.set_status(Status(StatusCode.OK))
                shared_otel_state.current_span.end()
                shared_otel_state.current_span = None
            shared_otel_state.is_generating = False

        elif isinstance(frame, InterruptionFrame):
            if shared_otel_state.current_span:
                shared_otel_state.current_span.set_attribute("event", "barge_in")
                shared_otel_state.current_span.set_status(Status(StatusCode.ERROR, "Interrupted"))
                shared_otel_state.current_span.end()
                shared_otel_state.current_span = None
            shared_otel_state.is_generating = False

        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)