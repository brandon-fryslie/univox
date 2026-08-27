"""
Univox Voice Agent - Pipecat Pipeline Implementation (Refactored)

This module implements a real-time voice agent using Pipecat 0.0.101 with:
- LiveKit transport for WebRTC audio streaming
- SenseVoice STT for speech-to-text
- InputManager for concurrent Voice/Text handling
- OpenAI-compatible LLM for response generation
- CosyVoice TTS OR ElevenLabs TTS (Configurable)

Pipeline Flow:
    User Audio → STT → [InputManager] → User Aggregator → LLM → TTS → Transport Output → Assistant Aggregator
"""

import os
import sys
import json
import socket
import asyncio
import time
import re
import gc
import webrtcvad
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse
from typing import Optional, Tuple

from loguru import logger
from dotenv import load_dotenv

# Load environment variables before any imports that might need them
load_dotenv()

# Pipecat Core
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection

# Pipecat Transport
from pipecat.transports.livekit.transport import LiveKitTransport, LiveKitParams

# Pipecat VAD
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams

# Pipecat LLM
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_context import LLMContext, LLMContextMessage
from pipecat.processors.aggregators.sentence import SentenceAggregator

# Custom TTS Services
from processors.tts_elevenlabs import create_elevenlabs_tts

# Handle Pipecat version compatibility (0.0.100 vs 0.0.101+)
try:
    from pipecat.processors.aggregators.llm_response import LLMContextAggregatorPair
    # 🟢 CRITICAL PATCH: Fix RuntimeWarning in Pipecat 0.0.101
    # The library calls an async timeout handler synchronously. We must wrap it.
    from pipecat.processors.aggregators import llm_response
    if hasattr(llm_response, "TurnAnalyzerUserTurnStopStrategy"):
        Strategy = llm_response.TurnAnalyzerUserTurnStopStrategy
        if asyncio.iscoroutinefunction(Strategy._timeout_handler):
            original = Strategy._timeout_handler
            def patched_handler(self):
                asyncio.create_task(original(self))
            Strategy._timeout_handler = patched_handler
            logger.info("🚑 [Patch] Applied fix for Pipecat TurnAnalyzer timeout")
except ImportError:
    from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair

# Pipecat Frames
from pipecat.frames.frames import (
    Frame,
    StartFrame,
    StopFrame,
    EndFrame,
    AudioRawFrame,
    UserAudioRawFrame,
    TranscriptionFrame,
    TextFrame,
    CancelFrame,
    InterruptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    TTSAudioRawFrame,
    LLMFullResponseStartFrame,
    LLMFullResponseEndFrame,
    InterimTranscriptionFrame
)

# OpenTelemetry Tracing
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, ConsoleSpanExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource

# Traces go to the collector, which is what forwards them to Jaeger.
#
# This used to read a second variable, OTEL_EXPORTER_OTLP_ENDPOINT, defaulting to
# univox-jaeger - a service that only exists under the monitoring profile, and one
# compose never passed that variable for. So every export failed whenever monitoring
# was not selected, which is the normal case. Reading the one endpoint compose
# actually supplies leaves a single name for a single fact.
# [LAW:one-source-of-truth]
otel_resource = Resource(attributes={"service.name": "univox-agent"})
otel_provider = TracerProvider(resource=otel_resource)
otel_endpoint = os.getenv("OTEL_COLLECTOR_ENDPOINT", "").strip()

# ⚡ FIX: Use SimpleSpanProcessor to instantly fire traces over the network, bypassing RAM buffers
# Exporting to nowhere is worse than not exporting: it retries, fails, and buries the
# log in errors about a collector nobody asked for. Say so once and carry on.
if otel_endpoint:
    otel_provider.add_span_processor(
        SimpleSpanProcessor(OTLPSpanExporter(endpoint=otel_endpoint, insecure=True)))
else:
    logger.warning("🔭 [OTEL] OTEL_COLLECTOR_ENDPOINT unset - traces stay on the console")
# 🔭 NEW: Standard Out Exporter (Console)
otel_provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
trace.set_tracer_provider(otel_provider)

# 🔭 NEW: OpenTelemetry Metrics (Strict Push Architecture via gRPC)
from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter

# ⚡ FIX: Route metrics to the OTel Collector (Message Bus), NOT Jaeger
collector_endpoint = os.getenv("OTEL_COLLECTOR_ENDPOINT", "http://univox-otel-collector:4317")

# Pushes metrics asynchronously to the Collector every 2 seconds
metric_reader = PeriodicExportingMetricReader(
    OTLPMetricExporter(endpoint=collector_endpoint, insecure=True),
    export_interval_millis=2000
)
otel_metric_provider = MeterProvider(resource=otel_resource, metric_readers=[metric_reader])
metrics.set_meter_provider(otel_metric_provider)

# Custom Services
from processors.otel_processor import OTelStartProcessor, OTelEndProcessor
from processors.stt_sensevoice import SenseVoiceSTTService
from processors.redis_publisher import RedisTelemetryPublisher
from processors.tts_cosyvoice import CosyVoiceTTSService
from processors.keyword_interrupter import KeywordInterrupter
from processors.text_output_service import TextOutputService
from processors.input_manager import InputManager
from processors.audio_resampler import AudioResamplerProcessor

from processors.audio_diagnostics import AudioDiagnosticsProcessor
from processors.vad_truncator import OutputVADTruncator
from processors.hallucination_detector import HallucinationDetector
from processors.loopback_dumper import LoopbackState, LoopbackTextCatcher, LoopbackAudioDumper
from processors.volume_attenuator import VolumeAttenuator
from processors.tts_elevenlabs import create_elevenlabs_tts
# MoshiWebSocketService is imported lazily inside the multimodal branch below.
# It pulls in `sphn`, a Rust/pyo3 extension with no linux/arm64 wheel, so a
# module-level import makes the whole agent unbuildable on Apple Silicon even in
# cascading mode, where Moshi is never constructed.
# =============================================================================
# CONSTANTS
# =============================================================================

SYSTEM_PROMPT = (
    "Univox, you are a spoken voice assistant. You must speak in very short, punchy, conversational sentences. Never use sentences longer than 15 words. Avoid complex lists and semicolons."
    "Your goal is to demonstrate your capabilities in a succinct way. "
    "Your output will be spoken aloud, so avoid special characters that can't easily be spoken. Do not use parentheses or provide metric and imperial conversions."
    "Do not use emojis or bullet points. Respond to what the user said in a creative and helpful way."
    )

GREETING_MESSAGE = "Hello! I am Univox. How can I help you today?"

# Optimized VAD Presets
VAD_PRESETS = {
    # Recommended for most users: Triggers fast (0.1s) but avoids breathing noise
    "balanced": VADParams(
        confidence=0.6,      # Slightly lower to catch "soft" starts like 'h' or 'f'
        start_secs=0.05,      # ⚡ CUT from 0.2 -> 0.1 (Triggers 2x faster)
        stop_secs=0.8,       # Waits 0.8s of silence before sending
        min_volume=0.05       # ⚡ CUT from 0.6 -> 0.3 (Catches quiet starts)
    ),
    
    # Use this if "balanced" still cuts off the start
    "sensitive": VADParams(
        confidence=0.4,      # Aggressive speech detection
        start_secs=0.03,     # ⚡ Almost instant trigger (50ms)
        stop_secs=1.0,       # Slightly longer wait to prevent cutting mid-sentence
        min_volume=0.02       # Detects whispers/background noise
    ),
    
    # Use in noisy environments (cafes, loud fans)
    "strict": VADParams(
        confidence=0.8, 
        start_secs=0.3, 
        stop_secs=1.0, 
        min_volume=0.1
    ),
    
    # Use for thoughtful conversations with long pauses
    "patient": VADParams(
        confidence=0.6, 
        start_secs=0.1,      # Fast start
        stop_secs=1.5,       # ⏳ Long wait (1.5s) for pauses
        min_volume=0.05
    ),
}

# =============================================================================
# Logs
# =============================================================================

# Get log level from .env (default to INFO)
LOG_LEVEL = os.getenv("AGENT_LOG_LEVEL", "INFO").upper()

logger.remove()
logger.add(
    sys.stderr,
    level=LOG_LEVEL,
    format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <level>{level: <8}</level> |"
    " <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
)

logger.info(f"📝 Logger initialized at level: {LOG_LEVEL}")

# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def is_host_available(url: str, timeout: int = 3) -> bool:
    """Check if a host is reachable via TCP connection."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.close()
        return True
    except (socket.timeout, socket.error):
        return False


@dataclass(frozen=True)
class LLMConfig:
    """What the agent asks the language model server for, as actually configured."""
    model: str
    api_key: str
    max_tokens: int
    timeout: float


def resolve_llm_config() -> LLMConfig:
    """Parse the LLM settings from the environment into a value proving they were set.

    The model name and key used to be literals at the construction site while compose
    passed them as settings, so an operator could configure one model and the agent
    would silently ask for another. The environment is now the only source for these.
    [LAW:one-source-of-truth] [LAW:parse-dont-validate]
    """
    model = os.getenv("LLM_MODEL_NAME", "").strip()
    api_key = os.getenv("LLM_API_KEY", "").strip()
    # No default is the honest choice: these name a model and a credential on a server
    # this agent does not own, so inventing values here would reintroduce exactly the
    # mismatch this parser exists to remove. [LAW:no-silent-failure]
    missing = [n for n, v in (("LLM_MODEL_NAME", model), ("LLM_API_KEY", api_key)) if not v]
    if missing:
        raise RuntimeError(f"LLM is unconfigured: {', '.join(missing)} not set")
    return LLMConfig(
        model=model,
        api_key=api_key,
        max_tokens=int(os.getenv("LLM_MAX_TOKENS", "1024")),
        timeout=float(os.getenv("LLM_TIMEOUT", "30")),
    )


def resolve_service_url(local_url: str, remote_url: str, service_name: str) -> str:
    """Return a URL for service_name that answered a TCP connection just now.

    Local is preferred, remote is the fallback, and nothing reachable is an error
    rather than a return value. This used to log "neither available" and then hand
    back the local URL regardless, so a genuinely missing dependency produced one
    red line at startup and an inexplicable failure at first speech - far enough
    apart that the second never pointed at the first. Raising lets the restart
    policy retry until the dependency is actually up. [LAW:no-silent-failure]
    """
    # An unset URL is not a candidate. urlparse("") yields no hostname, and probing
    # that connects to localhost, which can succeed by accident and select a URL the
    # operator never configured. [LAW:parse-dont-validate]
    candidates = [(kind, url) for kind, url in
                  (("local", local_url), ("remote", remote_url)) if url.strip()]
    if not candidates:
        raise RuntimeError(
            f"{service_name} is unconfigured: neither a local nor a remote URL is set"
        )
    # Readiness is a condition to wait for, not an instant to sample. Restarting a
    # container resets its /etc/hosts, and the shim that publishes
    # host.docker.internal is applied moments afterwards, so a probe at t=0 can fail
    # for a dependency that is perfectly healthy. Sampling once turned that into a
    # crash loop: exit, restart, reset the hosts file, probe too early, exit again.
    # Waiting for a condition with a deadline is not the same as pretending the
    # check passed - when the deadline expires this still refuses to start.
    # [LAW:no-ambient-temporal-coupling]
    deadline = time.time() + float(os.getenv("SERVICE_RESOLVE_TIMEOUT_SECS", "90"))
    while True:
        for kind, url in candidates:
            if is_host_available(url):
                logger.info(f"📡 [{service_name}] using {kind} endpoint {url}")
                return url
        if time.time() >= deadline:
            raise RuntimeError(
                f"{service_name} is unreachable: nothing answered at "
                + ", ".join(url for _, url in candidates)
            )
        logger.info(f"⏳ [{service_name}] not answering yet - waiting")
        time.sleep(3)


def get_participant_id(participant) -> str:
    """Extract participant ID from various participant object types."""
    if isinstance(participant, str):
        return participant
    return getattr(participant, "identity", "N/A")


def get_participant_name(participant, transport) -> str:
    """Extract participant name from participant object or transport cache."""
    p_id = get_participant_id(participant)
    remote_participants = getattr(transport, "_remote_participants", {})
    if p_id in remote_participants:
        return getattr(remote_participants[p_id], "name", "N/A")
    return "N/A"

# 🟢 NEW: Tunable Buffering Chat Service
# Replaces TextOutputService to provide "tuned masochism" (buffered output)
class TunableTextOutputService(FrameProcessor):
    def __init__(self, transport, room_name, buffer_size=30):
        super().__init__()
        self.transport = transport
        self.room_name = room_name
        self.buffer_size = buffer_size
        self._buffer = []
        self._buffer_len = 0

    async def process_frame(self, frame, direction):
        # 🟢 Pass frame downstream FIRST (to SentenceAggregator -> TTS)
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)

        # 🟢 Then handle UI side-effects (JSON stream)
        if isinstance(frame, TextFrame):
            self._buffer.append(frame.text)
            self._buffer_len += len(frame.text)
            
            # Flush if buffer gets too big or hits sentence end
            if self._buffer_len >= self.buffer_size or any(p in frame.text for p in [".", "!", "?", "\n"]):
                await self._publish_buffer()
                
        elif isinstance(frame, LLMFullResponseStartFrame):
            # Tell UI to start a new message block
            payload = json.dumps({"type": "agent_response_start"})
            await self._send_payload(payload)
            
        elif isinstance(frame, LLMFullResponseEndFrame):
            await self._publish_buffer()

    async def _publish_buffer(self):
        if not self._buffer: return
        text = "".join(self._buffer)
        self._buffer = []
        self._buffer_len = 0
        
        logger.debug(f"💬 [UI Chat] Sending chunk: '{text}'")
        payload = json.dumps({"type": "agent_text_buffer", "text": text})
        await self._send_payload(payload)
        
    async def _send_payload(self, payload):
        if hasattr(self.transport, "_client") and self.transport._client and self.transport._client.room:
            try:
                await self.transport._client.room.local_participant.publish_data(
                    payload.encode('utf-8'),
                    reliable=True
                )
            except Exception as e:
                logger.warning(f"Failed to publish UI buffer: {e}")

# 🟢 NEW: Filler Word Processor (Path 3: Architectural Illusion)
import random

class FillerWordProcessor(FrameProcessor):
    """
    Injects a filler word immediately when the LLM starts processing
    to mask the 3-6 second Time-To-First-Byte (TTFB) latency.
    """
    def __init__(self):
        super().__init__()
        # ⚡ We add a trailing space so the Sentence Aggregator flushes it instantly!
        self.fillers = ["Hmm... ", "Let's see... ", "Well... ", "Umm... "]

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        
        if isinstance(frame, LLMFullResponseStartFrame):
            # Pass the start frame down first
            await self.push_frame(frame, direction)
            
            # Instantly push a filler word
            filler = random.choice(self.fillers)
            logger.info(f"🎭 [Filler Word] Injecting latency mask: '{filler}'")
            await self.push_frame(TextFrame(filler), direction)
            return
            
        await self.push_frame(frame, direction)

class MultimodalSTTPassthrough(FrameProcessor):
    """
    Architectural Fix: Wraps the STT service so it transcribes the user
    WITHOUT acting as a tollbooth. It feeds a copy of the audio to STT,
    but instantly pushes the original audio downstream to Moshi.
    """
    def __init__(self, stt_service):
        super().__init__()
        self._stt = stt_service
        self._stt_started = False
        # Hijack the STT's output so ONLY transcriptions flow through us
        self._stt.push_frame = self._stt_push_frame

    async def _stt_push_frame(self, frame: Frame, direction: FrameDirection):
        # ⚡ We ONLY let the STT emit Text. We silently drop its control/audio frames 
        # so they don't duplicate and crash the downstream processors.
        if isinstance(frame, (TranscriptionFrame, InterimTranscriptionFrame)):
            await self.push_frame(frame, direction)

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        # 1. FAST LANE: Push EVERYTHING (including the critical StartFrame) downstream immediately
        await self.push_frame(frame, direction)

        # 2. OBSERVATION LANE: Feed a safe copy to the STT service
        if isinstance(frame, StartFrame):
            self._stt_started = True
            await self._stt.process_frame(frame, direction)
        elif self._stt_started:
            try:
                await self._stt.process_frame(frame, direction)
            except Exception:
                # Ignore STT errors on non-audio internal transport frames
                pass

# =============================================================================
# TRANSPORT MONITOR (Debug Tool)
# =============================================================================

class TransportMonitor(FrameProcessor):
    """
    Debug processor to monitor frame flow through the pipeline.
    Logs lifecycle frames (Start/Stop/End) for debugging.
    Remove from production pipeline if not needed.
    """
    
    def __init__(self):
        super().__init__()
        logger.info("🔍 [TransportMonitor] Initialized")

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        # Log all frame types for debugging
        frame_type = type(frame).__name__
        if isinstance(frame, (StartFrame, StopFrame, EndFrame)):
            logger.info(f"🔍 [TransportMonitor] {frame_type} | Dir: {direction}")
        elif isinstance(frame, (UserStartedSpeakingFrame, UserStoppedSpeakingFrame)):
            logger.info(f"🔍 [TransportMonitor] {frame_type} | Dir: {direction}")
        elif isinstance(frame, TranscriptionFrame):
            logger.info(f"🔍 [TransportMonitor] {frame_type}: '{frame.text[:200]}...' | Dir: {direction}")
        elif isinstance(frame, TextFrame):
            pass # Keep console clean, rely on SentenceAggregator logs
        elif isinstance(frame, LLMFullResponseStartFrame):
            logger.info(f"🔍 [TransportMonitor] {frame_type} | Dir: {direction}")
        else:
            # Log other frame types at debug level
            logger.debug(f"🔍 [TransportMonitor] {frame_type} | Dir: {direction}")
        
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)

# =============================================================================
# EVENT HANDLERS
# =============================================================================

def register_event_handlers(
        transport, 
        task, 
        running_task, 
        tts=None, 
        llm=None, 
        context=None, 
        keyword_interrupter=None,
        input_manager=None,
        chat_publisher=None  # <--- Added chat_publisher
    ):
    """
    Register all LiveKit transport event handlers.
    
    Event handlers are registered as closures to capture dependencies.
    
    Args:
        transport: LiveKit transport instance
        task: Pipeline task
        running_task: Current asyncio task
        tts: TTS service instance (for cancellation)
        llm: LLM service instance (for direct text processing)
        context: LLM context (for conversation history)
        keyword_interrupter: Keyword interrupter instance
        input_manager: InputManager instance (for text handling)
        chat_publisher: TextOutputService instance (for pushing responses to chat)
    """
    # Track shutdown task to cancel if participant reconnects
    import asyncio
    shutdown_task_ref: dict = {"task": None}
    # Guards the restart below against firing twice: the intentional teardown
    # disconnects the room itself, which raises on_disconnected on the way out.
    rejoining: dict = {"started": False}
    
    @transport.event_handler("on_connected")
    async def on_connected(transport):
        """Called when the agent connects to the LiveKit room."""
        p_id = getattr(transport, "participant", "Agent")
        logger.info(f"🤖 [Agent] Connected as: {p_id}")
        await transport.set_metadata(json.dumps({
            "is_bot": True,
            "role": "assistant",
            "can_speak": True,
            "features": ["audio", "transcription", "chat"]
        }))

    @transport.event_handler("on_disconnected")
    async def on_disconnected(transport):
        """The agent has left the room, so restart and rejoin it.

        The reconnection grace period assumes the agent is still in the room to
        notice someone coming back. Once the transport is out, that premise is
        false: a user who rejoins finds an empty room, and the agent sits out the
        rest of the grace serving nobody while its container still reports healthy.
        Replacing the process now costs one boot and has it waiting again in
        seconds. This is the same process replacement the intentional teardown
        performs, reached sooner and for the same reason.
        """
        p_id = getattr(transport, "participant", "Agent")
        logger.info(f"🔌 [Agent] Disconnected: {p_id}")
        if rejoining["started"]:
            return
        rejoining["started"] = True
        logger.warning("♻️ [Agent] Left the room - restarting to rejoin")
        await input_manager.shutdown()
        os.execl(sys.executable, sys.executable, *sys.argv)

    @transport.event_handler("on_participant_connected")
    async def on_participant_connected(transport, participant):
        """Called when a new participant joins the room."""
        p_id = get_participant_id(participant)
        p_name = get_participant_name(participant, transport)
        logger.info(f"🤝 [Participant] Connected: {p_id} ({p_name})")
        
        # Read participant metadata to get preferred codec
        try:
            metadata = getattr(participant, "metadata", None)
            if metadata and tts != None:
                metadata_dict = json.loads(metadata) if isinstance(metadata, str) else metadata
                preferred_codec = metadata_dict.get("preferred_codec", None)
                if preferred_codec:
                    # Note: Not all TTS providers support set_codec
                    if hasattr(tts, "set_codec"):
                        logger.info(f"🎧 [Participant] Preferred codec: {preferred_codec}")
                        tts.set_codec(preferred_codec)
        except Exception as e:
            logger.warning(f"⚠️ [Participant] Failed to read metadata: {e}")
        
        # Cancel any pending shutdown since participant reconnected
        if shutdown_task_ref["task"] and not shutdown_task_ref["task"].done():
            logger.info(f"✅ [Shutdown] Cancelled - participant {p_id} reconnected")
            shutdown_task_ref["task"].cancel()
            shutdown_task_ref["task"] = None
        
        try:
            await transport.set_metadata(json.dumps({"is_bot": True, "role": "assistant"}))
            logger.debug(f"✅ [Participant] Metadata set for {p_id}")
        except Exception as e:
            logger.warning(f"⚠️ [Participant] Failed to set metadata: {e}")

    @transport.event_handler("on_participant_disconnected")
    async def on_participant_disconnected(transport, participant):
        """Called when a participant leaves the room. Handles cleanup when room is empty."""
        p_id = get_participant_id(participant)
        logger.info(f"👋 [Participant] Disconnected: {p_id}")
        
        # ⚡ FIX: Use transport._client.room to access the true LiveKit SDK state.
        # This native object knows your browser is in the room, bypassing Pipecat's buggy cache.
        if hasattr(transport, "_client") and transport._client and transport._client.room:
            remaining_count = len(transport._client.room.remote_participants)
        else:
            remaining_count = len(getattr(transport, "_remote_participants", {}))
            
        logger.debug(f"👥 [Participant] Remaining in room: {remaining_count}")
        
        if remaining_count == 0:
            logger.info("🚪 [Room] Empty - initiating shutdown")
            # Read grace period from environment (default: 300 seconds)
            grace_secs = int(os.getenv("AGENT_USER_RECONNECTION_GRACE_PERIOD_SECS", "300"))
            # Start shutdown as background task (non-blocking)
            # 🟢 UPDATED: Pass input_manager for clean shutdown
            shutdown_task_ref["task"] = asyncio.create_task(
                _shutdown(transport, task, running_task, input_manager, user_reconnection_grace_period_secs=grace_secs)
            )

    @transport.event_handler("on_first_participant_joined")
    async def on_first_participant_joined(transport, participant, *args):
        """
        Called when the first participant joins.
        Sends StartFrame to initialize the pipeline.
        """
        p_id = get_participant_id(participant)
        logger.info(f"🥇 [Participant] First joined: {p_id}")
        
        # ⚡ FIX: Queue StartFrame INSTANTLY before any audio packets arrive
        logger.info("🎬 [Pipeline] Queuing StartFrame for participant initialization")
        await task.queue_frame(StartFrame())

        # Brief delay for connection stabilization before unmuting
        await asyncio.sleep(1)
        await transport.unmute_participant(p_id)
        
        # 🟢 NATIVE TRIGGER: Simulate the user saying "hello"
        # The LLM will natively process this and respond with the greeting organically.
        logger.info("👋 [Greeting] Triggering LLM native greeting")
        
        # ⚡ FIX: RTVI strict validation requires ISO string timestamps
        iso_timestamp = datetime.now(timezone.utc).isoformat()
        await task.queue_frame(TranscriptionFrame(text="hello", user_id=p_id, timestamp=iso_timestamp))
        await task.queue_frame(UserStoppedSpeakingFrame())

    @transport.event_handler("on_audio_track_subscribed")
    async def on_audio_track_subscribed(transport, track, publication=None, participant=None):
        """Called when an audio track is subscribed."""
        p_id = get_participant_id(participant)
        logger.debug(f"👂 [Audio] Track subscribed from: {p_id}")

    @transport.event_handler("on_audio_track_unsubscribed")
    async def on_audio_track_unsubscribed(transport, track, publication=None, participant=None):
        """Called when an audio track is unsubscribed."""
        p_id = get_participant_id(participant)
        logger.debug(f"🔇 [Audio] Track unsubscribed from: {p_id}")

    @transport.event_handler("on_video_track_subscribed")
    async def on_video_track_subscribed(transport, track, publication=None, participant=None):
        """Called when a video track is subscribed."""
        p_id = get_participant_id(participant)
        logger.debug(f"👀 [Video] Track subscribed from: {p_id}")

    @transport.event_handler("on_video_track_unsubscribed")
    async def on_video_track_unsubscribed(transport, track, publication=None, participant=None):
        """Called when a video track is unsubscribed."""
        p_id = get_participant_id(participant)
        logger.debug(f"🙈 [Video] Track unsubscribed from: {p_id}")

    @transport.event_handler("on_data_received")
    async def on_data_received(transport, data, participant):
        """
        Handle all data channel messages from frontend.
        
        Message types:
        - user_text: Text message from user
        - user_audio_start/end: Audio stream control
        - user_audio_chunk: Audio data (handled separately)
        - barge_in: Interruption request
        - connection_ping: Health check
        - config_update: Configuration changes
        """
        p_id = get_participant_id(participant)
        
        try:
            payload = data.decode('utf-8') if isinstance(data, bytes) else str(data)
            json_data = json.loads(payload)
            msg_type = json_data.get("type")
            msg_id = json_data.get("messageId", "unknown")
            
            logger.debug(f"📨 [Data] Received {msg_type} from {p_id} (id: {msg_id})")
            
            # Handle barge-in immediately (highest priority)
            if msg_type == "barge_in":
                await _handle_barge_in(transport, task, json_data, p_id)
                return
            
            # Handle user text message - ROUTED THROUGH INPUT MANAGER
            if msg_type == "user_text":
                if input_manager:
                    await _handle_user_text_via_manager(input_manager, transport, json_data, p_id)
                else:
                    logger.error("❌ [Agent] InputManager not initialized, cannot handle text")
                return
            
            # Handle audio stream control
            if msg_type in ["user_audio_start", "user_audio_end"]:
                await _handle_audio_control(transport, task, json_data, p_id)
                return
            
            # Handle health check
            if msg_type == "connection_ping":
                await _handle_ping(transport, json_data, p_id)
                return
            
            # Handle configuration updates
            if msg_type == "config_update":
                await _handle_config_update(transport, json_data, p_id, keyword_interrupter)
                return

            # ⚡ FIX: Catch WebRTC stats piped from the frontend and log them cleanly
            if msg_type == "webrtc_stats":
                jitter = json_data.get("jitter_ms", 0)
                loss = json_data.get("packet_loss", 0)
                logger.info(f"🌐 [WebRTC Stats] Jitter: {jitter:.2f}ms | Packet Loss: {loss}")
                return
            
            # Legacy/Fallback
            if msg_type is None and "message" in json_data:
                # Basic fallback text injection
                if input_manager:
                    await input_manager.receive_text(json_data["message"], p_id)
                return
            
        except json.JSONDecodeError:
            logger.debug(f"📦 [Data] Binary data from {p_id}: {len(data)} bytes")
        except Exception as e:
            logger.error(f"❌ [Data] Error processing message: {e}")
            await _send_error(transport, p_id, "PROCESSING_ERROR", str(e))


async def _handle_barge_in(transport, task, data, participant_id):
    """Handle barge-in/interruption request."""
    reason = data.get("reason", "unknown")
    detected_word = data.get("detectedWord")
    
    logger.info(f"🛑 [BargeIn] From {participant_id}: {reason} (word: {detected_word})")
    await task.queue_frame(InterruptionFrame())
    
    await _send_status(transport, participant_id, "interrupted", {
        "reason": reason,
        "detectedWord": detected_word,
    })


async def _handle_user_text_via_manager(input_manager, transport, data, participant_id):
    """
    Handle text message from user - routes directly to LLM bypassing STT.
    
    This function:
    1. Cancels any ongoing TTS synthesis (barge-in behavior)
    2. Sends user text directly to LLM for processing via TranscriptionFrame
    3. The pipeline handles LLM → TTS flow automatically
    4. Response is sent via data channel through assistant aggregator
    
    Args:
        transport: LiveKit transport instance
        task: Pipeline task
        data: Message data containing text and metadata
        participant_id: ID of the participant sending the message
        tts: TTS service instance (optional, for cancellation)
        llm: LLM service instance (optional, for direct processing)
        context: LLM context (optional, for conversation history)
    """
    text = data.get("text", "").strip()
    message_id = data.get("messageId")
    timestamp = data.get("timestamp")
    
    if not text:
        logger.warning(f"⚠️ [Text] Empty message from {participant_id}")
        return
    
    # 1. Send acknowledgement immediately (UI responsiveness)
    ack_payload = json.dumps({
        "type": "message_ack",
        "messageId": _generate_message_id(),
        "timestamp": time.time() * 1000,
        "inReplyTo": message_id,
        "status": "received",
    })
    
    try:
        if hasattr(transport, "_client") and transport._client and transport._client.room:
            await transport._client.room.local_participant.publish_data(
                ack_payload.encode('utf-8'),
                reliable=True
            )
    except Exception as e:
        logger.warning(f"⚠️ [Text] Failed to send acknowledgment: {e}")

    # 2. Pass to InputManager
    # InputManager will handle creating InterruptionFrames, UserStartedSpeaking,
    # and TranscriptionFrames, and inject them into the pipeline safely.
    await input_manager.receive_text(
        text=text,
        user_id=participant_id,
        message_id=message_id,
        metadata={"timestamp": timestamp}
    )


async def _handle_audio_control(transport, task, data, participant_id):
    """Handle audio stream control messages."""
    msg_type = data.get("type")
    # Basic mute state tracking could happen here
    if msg_type == "user_audio_start":
        await task.queue_frame(UserStartedSpeakingFrame())
    else:
        await task.queue_frame(UserStoppedSpeakingFrame())


async def _handle_ping(transport, data, participant_id):
    """Handle connection health ping."""
    timestamp = data.get("timestamp")
    pong_payload = json.dumps({
        "type": "connection_pong",
        "timestamp": timestamp,
        "messageId": _generate_message_id(),
        "serverTime": time.time() * 1000,
    })
    try:
        if hasattr(transport, "_client") and transport._client and transport._client.room:
            await transport._client.room.local_participant.publish_data(
                pong_payload.encode('utf-8'),
                reliable=True
            )
    except Exception as e:
        logger.error(f"❌ [Ping] Failed to send pong: {e}")


async def _handle_config_update(transport, data, participant_id, keyword_interrupter):
    """Handle configuration updates."""
    feature = data.get("feature")
    enabled = data.get("enabled")
    
    logger.info(f"⚙️ [Config] Update from {participant_id}: {feature} = {enabled}")
    
    if feature == "wake_word" and keyword_interrupter:
        keyword_interrupter.enabled = enabled
    
    await _send_status(transport, participant_id, "config_updated", {
        "feature": feature,
        "enabled": enabled,
    })


async def _send_status(transport, participant_id, status, details=None):
    """Send status update to client."""
    payload = json.dumps({
        "type": "status_update",
        "status": status,
        "timestamp": time.time() * 1000,
        "messageId": _generate_message_id(),
        "details": details,
    })
    try:
        if hasattr(transport, "_client") and transport._client and transport._client.room:
            await transport._client.room.local_participant.publish_data(
                payload.encode('utf-8'),
                reliable=True
            )
    except Exception as e:
        logger.error(f"❌ [Status] Failed to send: {e}")


async def _send_error(transport, participant_id, code, message):
    """Send error message to client."""
    payload = json.dumps({
        "type": "error",
        "error": {
            "code": code,
            "message": message,
        },
        "timestamp": time.time() * 1000,
        "messageId": _generate_message_id(),
    })
    try:
        if hasattr(transport, "_client") and transport._client and transport._client.room:
            await transport._client.room.local_participant.publish_data(
                payload.encode('utf-8'),
                reliable=True
            )
    except Exception as e:
        logger.error(f"❌ [Error] Failed to send error: {e}")


def _generate_message_id():
    """Generate unique message ID."""
    return f"{int(time.time() * 1000)}-{os.urandom(4).hex()}"


async def _shutdown(transport, task, running_task, input_manager=None, user_reconnection_grace_period_secs: int = 300):
    """Clean shutdown of the agent when room is empty."""
    logger.info(f"⏳ [Shutdown] Waiting {user_reconnection_grace_period_secs}s for reconnection...")    
    try:
        for i in range(user_reconnection_grace_period_secs):
            await asyncio.sleep(1)
            
            # ⚡ FIX: Use the true LiveKit SDK state to check for participants
            if hasattr(transport, "_client") and transport._client and transport._client.room:
                remaining = len(transport._client.room.remote_participants)
            else:
                remaining = len(getattr(transport, "_remote_participants", {}))
                
            if remaining > 0:
                logger.info(f"✅ [Shutdown] Cancelled - {remaining} participant(s) reconnected")
                return
        
        logger.info("💀 [Shutdown] Grace period elapsed - starting clean shutdown...")

        # 🟢 ADDED: Stop InputManager FIRST to prevent "channel closed" errors
        if input_manager:
            await input_manager.shutdown()
            
        try:
            await transport.set_metadata(json.dumps({}))
        except Exception:
            pass
        
        # Disconnect from LiveKit room
        if hasattr(transport, "_client") and transport._client.room:
            try:
                await transport._client.room.disconnect()
            except Exception:
                pass
        
        # Gracefully cancel the Pipecat pipeline (sends CancelFrame to cleanly close WebRTC tracks)
        try:
            await task.cancel()
        except Exception:
            pass
        
        logger.info("✅ [Shutdown] Complete")
        
        # ⚡ THE "HOT RELOAD" FIX: Replace the process memory without killing the container PID
        import sys
        import os
        logger.warning("♻️ [Teardown] Replacing Python process memory space for pristine testing state...")
        os.execl(sys.executable, sys.executable, *sys.argv)
        
    except asyncio.CancelledError:
        logger.info("✅ [Shutdown] Cancelled - participant reconnected")
    except Exception as e:
        logger.error(f"❌ [Shutdown] Error: {e}")


# =============================================================================
# SERVICE INITIALIZATION
# =============================================================================

def initialize_services() -> Tuple[str, str, str]:
    """Resolve and return service URLs (STT, LLM, TTS)."""
    stt_url = resolve_service_url(
        os.getenv("STT_LOCAL_SERVER_URL", ""),
        os.getenv("STT_REMOTE_SERVER_URL", ""),
        "STT"
    )
    
    llm_url = resolve_service_url(
        os.getenv("LLM_LOCAL_SERVER_URL", ""),
        os.getenv("LLM_REMOTE_SERVER_URL", ""),
        "LLM"
    )
    
    tts_url = resolve_service_url(
        os.getenv("TTS_LOCAL_SERVER_URL", ""),
        os.getenv("TTS_REMOTE_SERVER_URL", ""),
        "TTS"
    )
    
    logger.info(f"📡 [Services] STT: {stt_url}")
    logger.info(f"🧠 [Services] LLM: {llm_url}")
    logger.info(f"🔊 [Services] TTS: {tts_url}")
    
    return stt_url, llm_url, tts_url


def create_transport(
    url: str, 
    token: str, 
    room_name: str, 
    vad_params: VADParams, 
    audio_in_sample_rate: int = 16000, 
    audio_out_sample_rate: int = 48000,
    vad_enabled: bool = True
) -> LiveKitTransport:
    """Create and configure the LiveKit transport."""
    return LiveKitTransport(
        url=url,
        token=token,
        room_name=room_name,
        params=LiveKitParams(
            # Audio Input (from user)
            audio_in_enabled=True,
            audio_in_sample_rate=audio_in_sample_rate,
            audio_in_channels=1,
            audio_in_passthrough=True,
            
            # Audio Output (to user)
            audio_out_enabled=True,
            audio_out_sample_rate=audio_out_sample_rate,
            audio_out_channels=1,
            
            # Voice Activity Detection
            vad_enabled=vad_enabled,
            # ⚡ FIX: Only attach the Silero analyzer if VAD is enabled
            vad_analyzer=SileroVADAnalyzer(params=vad_params) if vad_enabled else None,
        )
    )

# =============================================================================
# COMPUTE DIAGNOSTICS (Asyncio Lag Monitor)
# =============================================================================
async def compute_diagnostics_loop():
    from opentelemetry import metrics
    meter = metrics.get_meter("univox-agent")
    asyncio_hist = meter.create_histogram("univox_asyncio_block_time_ms")
    
    while True:
        start = time.perf_counter()
        await asyncio.sleep(0.1)
        # If the loop takes longer than 100ms to wake up, the main thread is blocked
        lag_ms = (time.perf_counter() - start - 0.1) * 1000
        if lag_ms > 1.0: 
            asyncio_hist.record(lag_ms)

# =============================================================================
# MAIN AGENT FUNCTION
# =============================================================================
async def run_agent(runner: PipelineRunner, url: str, token: str, room_name: str):
    """
    Main entry point for the voice agent.
    
    Sets up the pipeline, registers event handlers, and runs the agent.
    
    Args:
        runner: Pipecat PipelineRunner instance
        url: LiveKit server URL
        token: JWT token for authentication
        room_name: Name of the LiveKit room to join
    """
    asyncio.create_task(compute_diagnostics_loop()) # ⚡ Starts the Asyncio Monitor
    logger.info(f"🚀 [Agent] Starting | Room: {room_name}")
    
    running_task = asyncio.current_task()
    
    # -------------------------------------------------------------------------
    # Initialize Services
    # -------------------------------------------------------------------------
    stt_url, llm_url, tts_url = initialize_services()
    
    # Shared state for interruption coordination and input mode tracking
    # input_mode: "voice" or "text" - determines if TTS should synthesize
    speaking_state = {"is_speaking": False, "input_mode": "voice"}
    
    # STT Service
    stt = SenseVoiceSTTService(
        url=stt_url,
        speaking_state=speaking_state
    )

    llm_config = resolve_llm_config()
    logger.info(f"🧠 [LLM] model={llm_config.model}")
    # LLM Service
    llm = OpenAILLMService(
        base_url=llm_url,
        api_key=llm_config.api_key,
        model=llm_config.model,
        timeout=llm_config.timeout,
        max_retries=3,
        # Force brevity at the API level
        max_tokens=llm_config.max_tokens,
        temperature=0.7
    )
    
    from processors.tts_f5 import F5TTSService  # ⚡ NEW: Import F5 Service

    # -------------------------------------------------------------------------
    # TTS Service Selection (Routed via Custom Services)
    # -------------------------------------------------------------------------
    tts_provider = os.getenv("TTS_PROVIDER", "elevenlabs").lower()
    
    if tts_provider == "elevenlabs":
        logger.info("🔊 [TTS] Routing to ElevenLabs Provider")
        tts = create_elevenlabs_tts()
        
    elif tts_provider == "f5":
        logger.info(f"🔊 [TTS] Routing to F5-TTS Provider ({tts_url})")
        from processors.tts_f5 import F5TTSService
        tts = F5TTSService(api_url=tts_url, speaking_state=speaking_state)
        
    else:
        logger.info(f"🔊 [TTS] Routing to CosyVoice Provider ({tts_url})")
        enable_local_playback = os.getenv("TTS_ENABLE_LOCAL_PLAYBACK", "true").lower() == "true"
        tts = CosyVoiceTTSService(
            api_url=tts_url,
            speaking_state=speaking_state,
            enable_local_playback=enable_local_playback
        )
    
    # -------------------------------------------------------------------------
    # Configure VAD
    # -------------------------------------------------------------------------
    vad_profile = os.getenv("VAD_PROFILE", "balanced")
    vad_params = VAD_PRESETS.get(vad_profile, VAD_PRESETS["balanced"])
    logger.info(f"🎙️ [VAD] Profile: {vad_profile}")
    
    # -------------------------------------------------------------------------
    # Create Transport
    # -------------------------------------------------------------------------
    # ⚡ Dynamically adjust sample rate based on architecture
    voice_mode = os.getenv("AGENT_VOICE_MODE", "cascading")
    if voice_mode == "multimodal":
        # ⚡ FIX: Silero VAD strictly requires 16000Hz. Set LiveKit to 16kHz.
        transport = create_transport(url, token, room_name, vad_params, audio_in_sample_rate=16000, audio_out_sample_rate=24000, vad_enabled=True)
    else:
        transport = create_transport(url, token, room_name, vad_params, audio_in_sample_rate=16000, audio_out_sample_rate=48000, vad_enabled=True)

    # -------------------------------------------------------------------------
    # Configure Audio Diagnostics
    # -------------------------------------------------------------------------
    
    # ⚡ NEW: Instantiate the evaluator and pass the LiveKit transport for data piping
    audio_diagnostics = AudioDiagnosticsProcessor(transport=transport, emit_interval_sec=1.0)
    
    # -------------------------------------------------------------------------
    # Create Input Manager (Crucial for Concurrency)
    # -------------------------------------------------------------------------
    # InputManager sits after STT and handles:
    # 1. Buffering voice frames
    # 2. Accepting text via receive_text()
    # 3. Serializing output to LLM (preventing race conditions)
    # 4. Handling Text Barge-In Configuration
    
    text_barge_in_enabled = os.getenv("TEXT_BARGE_IN_ENABLED", "true").lower() == "true"
    
    # Parse interruption keywords (e.g. "stop,wait,cancel")
    text_interruption_keywords_raw = os.getenv("TEXT_INTERRUPTION_KEYWORDS", "stop,wait,hold on,cancel,silence")
    text_interruption_keywords = [k.strip() for k in text_interruption_keywords_raw.split(",") if k.strip()]
    
    # 🟢 CHANGED: Reduced voice_timeout_secs to 0.2s for snappier response
    input_manager = InputManager(
        transport=transport,
        voice_timeout_secs=0.2, 
        text_priority_boost=True,
        text_barge_in_enabled=text_barge_in_enabled,
        text_interruption_keywords=text_interruption_keywords,
        speaking_state=speaking_state  # Pass shared state for input_mode tracking
    )
    
    # -------------------------------------------------------------------------
    # Create LLM Context
    # Changes:
    # 1. Enforces brevity (reduces the 5s generation lag).
    # 2. Bans special chars/lists (fixes TTS "reading" symbols).
    # 3. Removes "filler" polite phrases (makes it feel snappier).
    # -------------------------------------------------------------------------
    messages: list[LLMContextMessage] = [
            {
                "role": "system",
                "content": (
                    "You are Univox, a real-time voice assistant. "
                    "Your constraints: "
                    "1. Speak conversationally (no markdown, lists, emojis, or parentheses). Do not provide metric/imperial conversions. "
                    "2. Be concise (1-2 sentences) for simple queries, but you may provide longer detailed responses if the user explicitly asks for lists, stories, or counting. "
                    "3. Do NOT start sentences with filler words like 'Umm', 'Ah', 'Well', or 'Let's see'. Give direct answers. "
                    "4. If the user says 'hello', reply simply: 'Hello! How can I help you today?' "
                    "5. Only speak English or Mandarin Chinese. "
                    "6. Spell out all numbers and symbols as words (e.g., write 'twenty three' instead of '23', and 'percent' instead of '%'). "
                    "7. CRITICAL: If you are counting or listing items, you MUST separate each item with a period, not a comma. For example, say 'One. Two. Three.' instead of 'One, two, three'."
                )
            }
        ]
    context = LLMContext(messages=messages)
    context_aggregators = LLMContextAggregatorPair(context)
    user_aggregator = context_aggregators.user()
    assistant_aggregator = context_aggregators.assistant()
    
    # -------------------------------------------------------------------------
    # Create KeywordInterrupter (Barge-In)
    # KeywordInterrupter detects keywords like "stop" and triggers immediate
    # TTS interruption for low-latency barge-in functionality.
    # It's placed BEFORE STT in the pipeline for fastest response.
    # -------------------------------------------------------------------------
    keyword_interrupter_enabled = os.getenv("KEYWORD_BARGE_IN_ENABLED", "true").lower() == "true"
    keyword_interrupter = None
    
    if keyword_interrupter_enabled:
        try:
            keyword_interrupter = KeywordInterrupter(
                input_sample_rate=16000,
            )
            logger.info("🎯 [KeywordInterrupter] Enabled")
        except Exception as e:
            logger.warning(f"⚠️ [KeywordInterrupter] Init failed: {e}")
    
    # -------------------------------------------------------------------------
    # Build Pipeline
    # Pipeline order:
    #   Transport Input → KeywordInterrupter → STT → User Aggregator → LLM → TTS → Transport Output → Assistant Aggregator → ChatPublisher
    # The KeywordInterrupter is placed BEFORE STT to enable low-latency barge-in
    # ChatPublisher captures responses and publishes to chat history
    # -------------------------------------------------------------------------
    
    # Create chat response publisher
    # 🟢 CHANGED: Replaced TextOutputService with TunableTextOutputService
    # Configurable buffering "masochism" - Default to 30 chars for better responsiveness
    chat_buffer_size = int(os.getenv("CHAT_BUFFER_SIZE", "30"))
    chat_publisher = TunableTextOutputService(transport, room_name=room_name, buffer_size=chat_buffer_size)
    
    # 🟢 NATIVE: Pipecat Sentence Aggregator (Industry Standard)
    sentence_aggregator = SentenceAggregator()

    # 🟢 NEW: Initialize the Latency Mask Plugin
    filler_word_processor = FillerWordProcessor()

    # 🟢 NEW: Initialize the Audio Resampler Plugin
    audio_resampler = AudioResamplerProcessor(target_sample_rate=48000)
    
    # ⚡ FIX: Explicitly set max_trailing_silence_ms to 1500 (1.5 seconds).
    # This prevents the truncator from dropping the pipeline during natural comma/period pauses.
    vad_truncator = OutputVADTruncator(sample_rate=48000, max_trailing_silence_ms=1500)
    
    # 🛠️ DEBUG: Initialize shared state loopback evaluation
    loopback_state = LoopbackState()
    loopback_text_catcher = LoopbackTextCatcher(state=loopback_state)
    loopback_audio_dumper = LoopbackAudioDumper(state=loopback_state, transport=transport, sample_rate=48000)

    # ⚡ FIX: Initialize the Volume Attenuator (80% volume)
    volume_attenuator = VolumeAttenuator(multiplier=0.8)
    
    # 🔭 NEW: # 🔭 NEW: Initialize Split Telemetry Processors
    otel_start = OTelStartProcessor()
    otel_end = OTelEndProcessor()
    
    from processors.telemetry import TelemetrySTTPreObserver, TelemetryInputObserver, TelemetryLLMObserver, TelemetryTTSObserver
    tel_stt_pre = TelemetrySTTPreObserver()
    tel_in = TelemetryInputObserver()
    tel_llm = TelemetryLLMObserver()
    tel_tts = TelemetryTTSObserver()

    if voice_mode == "multimodal":
        logger.info("🚀 [Architecture] Wiring Multimodal Mode with Non-Blocking STT")
        # Imported here, not at module scope: this is the only code path that needs
        # Moshi, and its `sphn` dependency has no arm64 wheel.
        from processors.moshi_service import MoshiWebSocketService
        moshi_url = os.getenv("MOSHI_LOCAL_SERVER_URL", "ws://univox-moshi:8998/api/chat")
        router_url = os.getenv("ROUTER_LOCAL_SERVER_URL", "http://univox-router:8001")
        moshi_engine = MoshiWebSocketService(ws_url=moshi_url, router_url=router_url)
        
        # ⚡ Initialize the Non-Blocking STT Wrapper
        passive_stt = MultimodalSTTPassthrough(stt_service=stt)
        
        # ⚡ Audio Gearbox: Upsamples the 16kHz Silero audio to 24kHz for Moshi
        moshi_resampler = AudioResamplerProcessor(target_sample_rate=24000)
        
        pipeline_processors: list[FrameProcessor] = [
            transport.input(),
            passive_stt,          # ⚡ STT transcribes your voice (16000Hz)
            moshi_resampler,      # ⚡ Upscales to 24000Hz 
            moshi_engine,         # ⚡ Moshi handles the conversation natively
            chat_publisher,       # ⚡ Publishes text to the Web UI Data Channel!
            transport.output(),
        ]
    else:
        logger.info("🚀 [Architecture] Wiring Cascading Mode (STT -> LLM -> TTS)")
        pipeline_processors: list[FrameProcessor] = [
            transport.input(),
            tel_stt_pre,            # 🔭 0. Measures incoming User Audio Duration
        ]

        pipeline_processors.extend([
            stt,
            otel_start,             # 🔭 PROBE MOVED: Intercepts TranscriptionFrame BEFORE InputManager swallows it
            input_manager,        
            tel_in,                 # 🔭 1. Starts stopwatch (After input_manager emits UserStoppedSpeaking)
            user_aggregator,
            llm,
            tel_llm,                # 🔭 2. Stops TTFT stopwatch & counts Tokens (After LLM)
            filler_word_processor,  
            chat_publisher,         
            sentence_aggregator,
            loopback_text_catcher,  
            tts,
            tel_tts,                # 🔭 3. Stops TTFB stopwatch (After TTS)
            RedisTelemetryPublisher(),               
            volume_attenuator,      
            audio_diagnostics,      
            audio_resampler,        
            vad_truncator,          
            loopback_audio_dumper,  
            otel_end,               # 🔭 BOTTOM: Catches TTSAudioRawFrame after generation
            transport.output(),
            assistant_aggregator,
        ])
        
    pipeline = Pipeline(pipeline_processors)
    logger.debug(f"🔗 [Pipeline] Processors: {[type(p).__name__ for p in pipeline.processors]}")
    
    # -------------------------------------------------------------------------
    # Create Pipeline Task
    # -------------------------------------------------------------------------
    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
    )
    
    # -------------------------------------------------------------------------
    # Register Event Handlers
    # -------------------------------------------------------------------------
    register_event_handlers(
        transport, 
        task, 
        running_task, 
        tts=tts, 
        llm=llm, 
        context=context, 
        keyword_interrupter=keyword_interrupter,
        input_manager=input_manager, # Pass the manager to handlers
        chat_publisher=chat_publisher # Pass the publisher to handlers
    )
    
    # -------------------------------------------------------------------------
    # Run Pipeline
    # -------------------------------------------------------------------------
    # NOTE: StartFrame is NOT queued here. It is queued exclusively in
    # on_first_participant_joined to ensure all downstream processors
    # (LLMUserAggregator, etc.) are initialized AFTER a participant joins.
    # Queuing StartFrame here would cause a race condition: the pipeline
    # would initialize before any participant is present, and a second
    # StartFrame from on_first_participant_joined would reset processor state.
    try:
        logger.info("▶️ [Pipeline] Starting runner (waiting for first participant to queue StartFrame)...")
        return await runner.run(task)
    except asyncio.CancelledError:
        logger.info("🔌 [Pipeline] Cancelled")
        # Ensure input manager cleans up
        await input_manager.shutdown()
    except Exception as e:
        logger.error(f"❌ [Pipeline] Error: {e}")
        await input_manager.shutdown()
        raise
    finally:
        # 🟢 ADDED: Force Garbage Collection to clean up C++ objects (Soxr/Nanobind)
        gc.collect()