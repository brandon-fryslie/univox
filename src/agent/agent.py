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

# Pipecat TTS (ElevenLabs Integration)
try:
    # 🟢 UPDATED: Fix Deprecation Warning (use .tts submodule)
    from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
except ImportError:
    logger.warning("⚠️ Could not import ElevenLabsTTSService. Ensure 'pipecat-ai[elevenlabs]' is installed.")
    ElevenLabsTTSService = None # Prevent NameError if not installed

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
)

# Custom Services
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from custom_services.stt_sensevoice import SenseVoiceSTTService
from custom_services.tts_cosyvoice import CosyVoiceTTSService
from custom_services.keyword_interrupter import KeywordInterrupter
from custom_services.text_output_service import TextOutputService
from custom_services.input_manager import InputManager
from custom_services.audio_resampler import AudioResamplerProcessor


# =============================================================================
# CONSTANTS
# =============================================================================

SYSTEM_PROMPT = (
    "Univox, you are a helpful LLM in a WebRTC call. "
    "Your goal is to demonstrate your capabilities in a succinct way. "
    "Your output will be spoken aloud, so avoid special characters that can't easily be spoken, "
    "such as emojis or bullet points. Respond to what the user said in a creative and helpful way."
)

GREETING_MESSAGE = "Hello! I am Univox. How can I help you today?"

# Optimized VAD Presets
VAD_PRESETS = {
    # Recommended for most users: Triggers fast (0.1s) but avoids breathing noise
    "balanced": VADParams(
        confidence=0.6,      # Slightly lower to catch "soft" starts like 'h' or 'f'
        start_secs=0.05,      # ⚡ CUT from 0.2 -> 0.1 (Triggers 2x faster)
        stop_secs=0.8,       # Waits 0.8s of silence before sending
        min_volume=0.3       # ⚡ CUT from 0.6 -> 0.3 (Catches quiet starts)
    ),
    
    # Use this if "balanced" still cuts off the start
    "sensitive": VADParams(
        confidence=0.4,      # Aggressive speech detection
        start_secs=0.03,     # ⚡ Almost instant trigger (50ms)
        stop_secs=1.0,       # Slightly longer wait to prevent cutting mid-sentence
        min_volume=0.2       # Detects whispers/background noise
    ),
    
    # Use in noisy environments (cafes, loud fans)
    "strict": VADParams(
        confidence=0.8, 
        start_secs=0.3, 
        stop_secs=1.0, 
        min_volume=0.7
    ),
    
    # Use for thoughtful conversations with long pauses
    "patient": VADParams(
        confidence=0.6, 
        start_secs=0.1,      # Fast start
        stop_secs=1.5,       # ⏳ Long wait (1.5s) for pauses
        min_volume=0.3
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


def resolve_service_url(local_url: str, remote_url: str, service_name: str) -> str:
    """
    Resolve service URL by checking local availability first, then remote.
    Returns the available URL or local URL as fallback with error logging.
    """
    if is_host_available(local_url):
        return local_url
    elif is_host_available(remote_url):
        return remote_url
    else:
        logger.error(f"❌ [{service_name}] Neither local ({local_url}) nor remote ({remote_url}) available")
        return local_url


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

# 🟢 NEW: Diagnostic TTS Service
# Wraps ElevenLabs to provide deep insights into API failures and stream health
if ElevenLabsTTSService:
    class DiagnosticElevenLabsTTS(ElevenLabsTTSService):
        # 🟢 FIX: Added *args, **kwargs to handle extra arguments from Pipecat framework
        async def run_tts(self, text: str, *args, **kwargs):
            logger.debug(f"🔍 [ElevenLabs] Requesting audio for: '{text}'")
            try:
                start_time = time.time()
                chunk_count = 0
                total_bytes = 0
                
                # 🟢 FIX: Pass *args, **kwargs to super() to ensure proper framework behavior
                async for frame in super().run_tts(text, *args, **kwargs):
                    if isinstance(frame, TTSAudioRawFrame):
                        chunk_count += 1
                        total_bytes += len(frame.audio)
                        if chunk_count == 1:
                            latency = (time.time() - start_time) * 1000
                            logger.info(f"🔊 [ElevenLabs] First Byte: {latency:.2f}ms | Size: {len(frame.audio)} bytes")
                    yield frame
                
                logger.info(f"✅ [ElevenLabs] Finished: {chunk_count} frames, {total_bytes} bytes")
                
                # Warning for empty/failed streams
                if total_bytes == 0:
                    logger.error(f"⚠️ [ElevenLabs] API returned 0 bytes for text: '{text}' (Check API Key / Quota)")
                    
            except Exception as e:
                logger.error(f"💥 [ElevenLabs] API Crash: {e}")
                raise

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

# 🟢 Adaptive Sentence Aggregator for Streaming TTS
class AdaptiveSentenceAggregator(FrameProcessor):
    def __init__(self, list_threshold=25, pressure_valve=120, flush_timeout=3.0):
        super().__init__()
        self._buffer = ""
        self.list_threshold = list_threshold
        self.pressure_valve = pressure_valve
        self.flush_timeout = flush_timeout
        self._buffer_start_time = 0.0
        
        # ⚡ ABBREVIATION SHIELD: Prevents splitting on "Mr. ", "Dr. ", etc.
        titles = r"(?<!\bMr)(?<!\bDr)(?<!\bMs)(?<!\bMrs)(?<!\bSt)(?<!\bMt)(?<!\bProf)"
        self.hard_pattern = re.compile(f'{titles}(?:[.!?]+(?:\\s|$)|[。！？]+)')
        
        # ⚡ NUMBER PROTECTION: Prevents splitting on "20,000"
        self.soft_pattern = re.compile(r'(?:(?<!\d)[,:;]+(?!\d)(?:\s|$)|[，；：]+)')

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)

        if isinstance(frame, TextFrame):
            if not self._buffer:
                self._buffer_start_time = time.time()
            
            self._buffer += frame.text
            
            while True:
                # Find all potential boundaries
                hard_matches = list(self.hard_pattern.finditer(self._buffer))
                soft_matches = list(self.soft_pattern.finditer(self._buffer))
                
                # Order them left-to-right as they appear in the buffer
                all_matches = sorted(hard_matches + soft_matches, key=lambda x: x.start())
                split_index = -1
                
                for match in all_matches:
                    is_hard = match in hard_matches
                    clause_length = match.start()
                    
                    if is_hard:
                        # TERMINAL PUNCTUATION: Always split
                        split_index = match.end()
                        break
                    else:
                        # ⚡ ADAPTIVE SBD POLICY ⚡
                        # 1. Fast List Detection: If clause is short, it's a list item -> SPLIT
                        if clause_length <= self.list_threshold:
                            split_index = match.end()
                            break
                        # 2. Pressure Valve: If buffer is massive, act as safety release -> SPLIT
                        elif len(self._buffer) >= self.pressure_valve:
                            split_index = match.end()
                            break
                        # 3. Conversational Prosody: It's a normal mid-sentence comma -> IGNORE
                
                # ⚡ TIME-BASED FALLBACK (Anti-Stall)
                if split_index == -1 and self._buffer:
                    if (time.time() - self._buffer_start_time) > self.flush_timeout:
                        if soft_matches:
                            split_index = soft_matches[-1].end()
                        else:
                            split_index = len(self._buffer)
                
                if split_index > 0:
                    sentence = self._buffer[:split_index]
                    self._buffer = self._buffer[split_index:]
                    self._buffer_start_time = time.time()
                    
                    if sentence.strip():
                        logger.info(f"🗣️ [TTS Queue] Sending chunk: '{sentence.strip()}'")
                        await self.push_frame(TextFrame(sentence), direction)
                else:
                    break
                    
        elif isinstance(frame, LLMFullResponseEndFrame):
            if self._buffer.strip():
                logger.info(f"🗣️ [TTS Queue] Flushing final chunk: '{self._buffer.strip()}'")
                await self.push_frame(TextFrame(self._buffer), direction)
            self._buffer = ""
            await self.push_frame(frame, direction)
            
        elif isinstance(frame, LLMFullResponseStartFrame):
            self._buffer = ""
            await self.push_frame(frame, direction)
            
        elif isinstance(frame, (CancelFrame, InterruptionFrame)):
            self._buffer = ""
            await self.push_frame(frame, direction)
            
        else:
            await self.push_frame(frame, direction)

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
        """Called when the agent disconnects from the LiveKit room."""
        p_id = getattr(transport, "participant", "Agent")
        logger.info(f"🔌 [Agent] Disconnected: {p_id}")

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
        Called when the first participant joins. Triggers greeting message.
        
        NOTE: Pipecat's PipelineTask automatically queues an internal StartFrame
        when runner.run(task) is called. This handler queues a SECOND StartFrame
        to re-initialize all downstream processors after the first participant joins.
        
        This is intentional: the internal StartFrame initializes the pipeline
        infrastructure, while this StartFrame ensures all processors (including
        LLMUserAggregator) are ready to process user input after a participant joins.
        
        InputManager handles both StartFrames correctly by clearing and re-setting
        _pipeline_started for each one, ensuring text inputs wait until the LATEST
        StartFrame has propagated to all downstream processors.
        
        The greeting TextFrame is queued AFTER StartFrame so that all processors
        have initialized before the first LLM/TTS response is generated.
        """
        p_id = get_participant_id(participant)
        logger.info(f"🥇 [Participant] First joined: {p_id}")
        
        # Brief delay for connection stabilization before unmuting
        await asyncio.sleep(1)
        await transport.unmute_participant(p_id)
        
        # Queue frames to the pipeline.
        # This ensures the greeting is both spoken (TTS) and logged to chat (TextOutputService).
        logger.info("🎬 [Pipeline] Queuing StartFrame and Greeting for participant initialization")
        await task.queue_frame(StartFrame())
        await task.queue_frame(LLMFullResponseStartFrame())
        await task.queue_frame(TextFrame(GREETING_MESSAGE))
        await task.queue_frame(LLMFullResponseEndFrame())
        
        logger.info(f"👋 [Greeting] Queued framed greeting for participant: {p_id}")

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


async def _shutdown(transport, task, running_task, user_reconnection_grace_period_secs: int = 300):
    """Clean shutdown of the agent when room is empty."""
    logger.info(f"⏳ [Shutdown] Waiting {user_reconnection_grace_period_secs}s for reconnection...")
    
    try:
        for i in range(user_reconnection_grace_period_secs):
            await asyncio.sleep(1)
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
        
        # Cancel the pipeline task
        if running_task:
            running_task.cancel()
        
        # Cancel the pipeline task
        try:
            await task.cancel()
        except Exception:
            pass
        
        logger.info("✅ [Shutdown] Complete")
        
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


def create_transport(url: str, token: str, room_name: str, vad_params: VADParams) -> LiveKitTransport:
    """Create and configure the LiveKit transport."""
    return LiveKitTransport(
        url=url,
        token=token,
        room_name=room_name,
        params=LiveKitParams(
            # Audio Input (from user)
            audio_in_enabled=True,
            audio_in_sample_rate=16000,
            audio_in_channels=1,
            audio_in_passthrough=True,
            
            # Audio Output (to user)
            audio_out_enabled=True,
            audio_out_sample_rate=48000,
            audio_out_channels=1,
            
            # Voice Activity Detection (Disabled in transport, handled by STT/InputManager)
            # 🟢 UPDATED: Enable Silero VAD here, so it emits UserStartedSpeaking/UserStoppedSpeaking frames
            vad_enabled=True,
            vad_analyzer=SileroVADAnalyzer(params=vad_params),
        )
    )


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

    llm_max_tokens = os.getenv("LLM_MAX_TOKENS", "1024")
    # LLM Service
    llm = OpenAILLMService(
        base_url=llm_url,
        api_key="sk-placeholder",
        model="Qwen/qwen2.5-coder-14b-instruct",
        timeout=30.0,
        max_retries=3,
        # Force brevity at the API level
        max_tokens=llm_max_tokens, 
        temperature=0.7
    )
    
    # -------------------------------------------------------------------------
    # TTS Service Selection (CosyVoice vs ElevenLabs)
    # -------------------------------------------------------------------------
    tts_provider = os.getenv("TTS_PROVIDER", "cosyvoice").lower()
    tts = None

    if tts_provider == "elevenlabs":
        logger.info("🔊 [TTS] Using ElevenLabs Provider")
        
        # ElevenLabs Configuration
        el_api_key = os.getenv("ELEVENLABS_API_KEY")
        el_voice_id = os.getenv("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb")
        el_model_id = os.getenv("ELEVENLABS_MODEL_ID", "eleven_multilingual_v2")

        if not el_api_key:
            logger.error("❌ [TTS] ELEVENLABS_API_KEY is missing!")
            raise ValueError("ELEVENLABS_API_KEY required for ElevenLabs TTS")

        try:
            # 🟢 UPDATED: Use Diagnostic ElevenLabs Wrapper if available
            if ElevenLabsTTSService:
                tts = DiagnosticElevenLabsTTS(
                    api_key=el_api_key,
                    voice_id=el_voice_id,
                    model=el_model_id,
                    # Optional: ElevenLabs optimization settings
                    stability=0.5,
                    similarity_boost=0.75
                )
                logger.info(f"✅ [TTS] Diagnostic ElevenLabs Initialized (Voice: {el_voice_id})")
            else:
                logger.error("❌ [TTS] ElevenLabs library not loaded")
        except NameError:
             logger.error("❌ [TTS] ElevenLabs module not imported. Check dependencies.")
             raise
    else:
        logger.info(f"🔊 [TTS] Using CosyVoice Provider ({tts_url})")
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
    transport = create_transport(url, token, room_name, vad_params)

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
                "1. Speak conversationally (no markdown, lists, or emojis). "
                "2. Be concise (1-2 sentences) for simple queries, but you may provide longer detailed responses if the user explicitly asks for lists, stories, or counting. "
                "3. Avoid filler phrases like 'I can help with that'—give direct answers. "
                "4. If the user says 'hello', reply simply: 'Hello! How can I help you today?'"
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
    
    # 🟢 NEW: Adaptive Sentence Aggregator
    # Toggles between Fast List (Latency) and Conversational (Prosody) automatically
    tts_flush_timeout = float(os.getenv("TTS_FLUSH_TIMEOUT", "3.0")) 
    sentence_aggregator = AdaptiveSentenceAggregator(
        list_threshold=25, 
        pressure_valve=150, 
        flush_timeout=tts_flush_timeout
    )
    logger.info(f"🗣️ [TTS Adaptive SBD] List Threshold: 25 chars | Pressure Valve: 150 chars")


    # 🟢 NEW: Initialize the Audio Resampler Plugin
    audio_resampler = AudioResamplerProcessor(target_sample_rate=48000)

    pipeline_processors: list[FrameProcessor] = [
        transport.input(),      
    ]
    
    if keyword_interrupter:
        pipeline_processors.append(keyword_interrupter)
    
    pipeline_processors.extend([
        stt,
        input_manager,          # Routes voice/text inputs, sets output mode
        user_aggregator,
        llm,
        chat_publisher,         # 1. Immediate UI updates (JSON) + Fast push downstream
        sentence_aggregator,    # 2. Aggregates tokens for TTS
        tts,                    # 3. TTS receives full sentences (Good prosody + Low Latency)
        audio_resampler,        # ⚡ 4. Format-agnostic plugin snaps ANY audio to 48kHz for WebRTC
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