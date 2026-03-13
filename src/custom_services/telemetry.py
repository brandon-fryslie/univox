import time
from loguru import logger
from opentelemetry import metrics
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.frames.frames import (
    Frame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    UserAudioRawFrame,
    TranscriptionFrame,
    TextFrame,
    TTSAudioRawFrame,
    AudioRawFrame,
    LLMFullResponseStartFrame
)

class PipecatTelemetryState:
    """Shared memory for the telemetry stopwatches"""
    def __init__(self):
        self.meter = metrics.get_meter("univox-agent")
        self.ttfb_histogram = self.meter.create_histogram("univox_agent_ttfb_seconds")
        self.ttft_histogram = self.meter.create_histogram("univox_agent_llm_ttft_seconds")
        self.tps_counter = self.meter.create_counter("univox_agent_llm_tokens_total")
        
        # ⚡ NEW: Missing Metrics for STT, TTS, WER, Chunk Sizes
        self.stt_time_hist = self.meter.create_histogram("univox_stt_processing_time_seconds")
        self.stt_audio_hist = self.meter.create_histogram("univox_stt_audio_duration_seconds")
        self.tts_time_hist = self.meter.create_histogram("univox_tts_processing_time_seconds")
        self.tts_audio_hist = self.meter.create_histogram("univox_tts_audio_duration_seconds")
        self.stt_confidence_hist = self.meter.create_histogram("univox_stt_confidence_score")
        self.tts_chunk_hist = self.meter.create_histogram("univox_tts_chunk_bytes")

        self.user_stop_time = 0.0
        self.is_generating = False
        self.has_seen_first_token = False
        self.has_seen_first_audio = False
        
        # RTF State Tracking
        self.stt_start_time = 0.0
        self.stt_audio_buffer_duration = 0.0
        self.tts_text_recv_time = 0.0

shared_telemetry = PipecatTelemetryState()

# 🔭 0. Pre-STT Observer (Measures incoming audio duration)
class TelemetrySTTPreObserver(FrameProcessor):
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, UserStartedSpeakingFrame):
            shared_telemetry.stt_start_time = time.time()
            shared_telemetry.stt_audio_buffer_duration = 0.0
        elif isinstance(frame, UserAudioRawFrame):
            # ⚡ FIX: Use safe getattr() for Pipecat's internal frame properties
            sample_rate = getattr(frame, "sample_rate", 16000)
            num_channels = getattr(frame, "num_channels", getattr(frame, "channels", 1))
            
            # Calculate duration of PCM 16-bit audio safely
            duration = len(frame.audio) / (sample_rate * num_channels * 2)
            shared_telemetry.stt_audio_buffer_duration += duration
            
        await self.push_frame(frame, direction)

# 🔭 1. Post-STT Observer
class TelemetryInputObserver(FrameProcessor):
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        
        if isinstance(frame, TranscriptionFrame):
            # Extract STT confidence (fallback to 0.95 if unavailable)
            confidence = getattr(frame, "confidence", 0.95)
            shared_telemetry.stt_confidence_hist.record(confidence)
            
        if isinstance(frame, UserStoppedSpeakingFrame):
            shared_telemetry.user_stop_time = time.time()
            shared_telemetry.is_generating = True
            shared_telemetry.has_seen_first_token = False
            shared_telemetry.has_seen_first_audio = False
            
            # Record STT RTF (Processing Time vs Audio Duration)
            if shared_telemetry.stt_start_time > 0:
                stt_proc_time = time.time() - shared_telemetry.stt_start_time
                shared_telemetry.stt_time_hist.record(stt_proc_time)
                shared_telemetry.stt_audio_hist.record(shared_telemetry.stt_audio_buffer_duration)
            
        await self.push_frame(frame, direction)

# 🔭 2. Post-LLM Observer
class TelemetryLLMObserver(FrameProcessor):
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        
        if isinstance(frame, (LLMFullResponseStartFrame, TextFrame)) and shared_telemetry.is_generating:
            if not shared_telemetry.has_seen_first_token:
                ttft = time.time() - shared_telemetry.user_stop_time
                shared_telemetry.ttft_histogram.record(ttft)
                shared_telemetry.has_seen_first_token = True
        
        if isinstance(frame, TextFrame):
            if shared_telemetry.is_generating:
                shared_telemetry.tps_counter.add(len(frame.text.split()))
            # Start timer for TTS chunk processing
            shared_telemetry.tts_text_recv_time = time.time()
            
        await self.push_frame(frame, direction)

# 🔭 3. Post-TTS Observer
class TelemetryTTSObserver(FrameProcessor):
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        
        if isinstance(frame, (TTSAudioRawFrame, AudioRawFrame)):
            chunk_bytes = len(frame.audio)
            shared_telemetry.tts_chunk_hist.record(chunk_bytes)
            
            # Record TTS RTF
            if shared_telemetry.tts_text_recv_time > 0:
                tts_proc_time = time.time() - shared_telemetry.tts_text_recv_time
                sr = getattr(frame, "sample_rate", 24000) # Default F5 fallback
                tts_audio_dur = chunk_bytes / (sr * getattr(frame, "channels", 1) * 2)
                shared_telemetry.tts_time_hist.record(tts_proc_time)
                shared_telemetry.tts_audio_hist.record(tts_audio_dur)
            
            # Record Overall TTFB
            if shared_telemetry.is_generating and shared_telemetry.has_seen_first_token and not shared_telemetry.has_seen_first_audio:
                if chunk_bytes > 100:
                    ttfb = time.time() - shared_telemetry.user_stop_time
                    shared_telemetry.ttfb_histogram.record(ttfb)
                    shared_telemetry.has_seen_first_audio = True
                    shared_telemetry.is_generating = False
            
        await self.push_frame(frame, direction)