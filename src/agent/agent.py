"""
Univox Voice Agent - Pipecat Pipeline Implementation

This module implements a real-time voice agent using Pipecat 0.0.101 with:
- LiveKit transport for WebRTC audio streaming
- SenseVoice STT for speech-to-text
- OpenAI-compatible LLM for response generation
- CosyVoice TTS for text-to-speech

Pipeline Flow:
    User Audio → STT → User Aggregator → LLM → TTS → Transport Output → Assistant Aggregator
"""

import os
import sys
import json
import socket
import asyncio
import time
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

# Handle Pipecat version compatibility (0.0.100 vs 0.0.101+)
try:
    from pipecat.processors.aggregators.llm_response import LLMContextAggregatorPair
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
)

# Custom Services
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from custom_services.stt_sensevoice import SenseVoiceSTTService
from custom_services.tts_cosyvoice import CosyVoiceTTSService
from custom_services.keyword_interrupter import KeywordInterrupter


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

# VAD Presets for different environments
VAD_PRESETS = {
    "balanced": VADParams(confidence=0.7, start_secs=0.2, stop_secs=0.8, min_volume=0.6),
    "sensitive": VADParams(confidence=0.5, start_secs=0.1, stop_secs=0.5, min_volume=0.4),
    "strict": VADParams(confidence=0.8, start_secs=0.3, stop_secs=1.0, min_volume=0.7),
    "patient": VADParams(confidence=0.7, start_secs=0.2, stop_secs=1.2, min_volume=0.6),
}

# =============================================================================
# Logs
# =============================================================================

# Get log level from .env (default to INFO)
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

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
        if isinstance(frame, (StartFrame, StopFrame, EndFrame)):
            logger.info(f"🔍 [TransportMonitor] {type(frame).__name__} | Dir: {direction}")
        # For troubleshooting purpose
        # elif isinstance(frame, AudioRawFrame):
        #     # Log every 50th frame to avoid flooding, or just log "Audio"
        #     logger.info(f"🔍 [TransportMonitor] AUDIO: {len(frame.audio)} bytes")
        await super().process_frame(frame, direction)


# =============================================================================
# CHAT RESPONSE PUBLISHER
# =============================================================================

class ChatResponsePublisher(FrameProcessor):
    """
    Captures LLM/assistant responses and publishes them to chat history via LiveKit data channel.
    
    This processor sits after the assistant aggregator in the pipeline and captures
    TextFrames containing the assistant's response, then publishes them to the room
    for display in the frontend chat history.
    """
    
    def __init__(self, transport):
        super().__init__()
        self._transport = transport
        self._current_response = ""
        self._is_collecting = False
        logger.info("💬 [ChatPublisher] Initialized")
    
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        # Capture TextFrames from assistant
        if isinstance(frame, TextFrame) and direction == FrameDirection.DOWNSTREAM:
            if not self._is_collecting:
                self._is_collecting = True
                self._current_response = ""
            
            self._current_response += frame.text
            
            # Log partial response
            logger.debug(f"📝 [ChatPublisher] Collecting: {frame.text[:30]}...")
        
        # When we get an InterruptionFrame or UserStartedSpeakingFrame, 
        # the response is complete - publish it
        if isinstance(frame, (InterruptionFrame, UserStartedSpeakingFrame)):
            if self._is_collecting and self._current_response.strip():
                await self._publish_response()
            self._is_collecting = False
            self._current_response = ""
            
            # IMPORTANT: Ensure InterruptionFrame is marked complete after processing
            # This prevents "has not completed after 2.0s" warnings from LLMUserAggregator
            if isinstance(frame, InterruptionFrame):
                if hasattr(frame, 'complete') and callable(getattr(frame, 'complete', None)):
                    try:
                        await frame.complete()
                        logger.debug("✅ [ChatPublisher] InterruptionFrame marked as complete")
                    except Exception as e:
                        logger.warning(f"⚠️ [ChatPublisher] Failed to complete frame: {e}")
        
        # Always propagate frame downstream
        await super().process_frame(frame, direction)
    
    async def _publish_response(self):
        """Publish the collected response to chat history."""
        if not self._current_response.strip():
            return
        
        response_text = self._current_response.strip()
        logger.info(f"📤 [ChatPublisher] Publishing response: {response_text[:50]}...")
        
        payload = json.dumps({
            "type": "chat_message",
            "messageId": _generate_message_id(),
            "timestamp": time.time() * 1000,
            "sender": "assistant",
            "text": response_text,
            "metadata": {
                "source": "voice_agent",
                "model": "qwen2.5-coder-14b-instruct",
            }
        })
        
        try:
            if hasattr(self._transport, "_client") and self._transport._client and self._transport._client.room:
                await self._transport._client.room.local_participant.publish_data(
                    payload.encode('utf-8'),
                    reliable=True
                )
                logger.debug(f"✅ [ChatPublisher] Published to chat history")
        except Exception as e:
            logger.error(f"❌ [ChatPublisher] Failed to publish: {e}")


# =============================================================================
# EVENT HANDLERS
# =============================================================================

def register_event_handlers(transport, task, running_task, tts=None, llm=None, context=None, keyword_interrupter=None):
    """
    Register all LiveKit transport event handlers.
    
    Event handlers are registered as closures to capture transport, task, running_task, tts, llm, and context.
    
    Args:
        transport: LiveKit transport instance
        task: Pipeline task
        running_task: Current asyncio task
        tts: TTS service instance (for cancellation)
        llm: LLM service instance (for direct text processing)
        context: LLM context (for conversation history)
        keyword_interrupter: Keyword interrupter instance
    """
    # Track shutdown task to cancel if participant reconnects
    # Using dict as mutable container for the task reference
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
            "features": ["audio", "transcription"]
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
            shutdown_task_ref["task"] = asyncio.create_task(
                _shutdown(transport, task, running_task, user_reconnection_grace_period_secs=grace_secs)
            )

    @transport.event_handler("on_first_participant_joined")
    async def on_first_participant_joined(transport, participant, *args):
        """Called when the first participant joins. Triggers greeting message."""
        p_id = get_participant_id(participant)
        logger.info(f"🥇 [Participant] First joined: {p_id}")
        
        # Unmute the participant and send greeting
        await asyncio.sleep(1)  # Brief delay for connection stabilization
        await transport.unmute_participant(p_id)
        
        # Queue greeting to trigger TTS
        await task.queue_frame(StartFrame())
        await task.queue_frame(TextFrame(GREETING_MESSAGE))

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
            
            # Handle user text message
            if msg_type == "user_text":
                await _handle_user_text(transport, task, json_data, p_id, tts=tts, llm=llm, context=context)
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
            
            # Legacy message handling (backward compatibility)
            if msg_type is None:
                # Old format - just has "message" field
                message = json_data.get("message", "")
                if message:
                    await task.queue_frames([
                        InterruptionFrame(),
                        UserStartedSpeakingFrame(),
                        TranscriptionFrame(
                            user_id=p_id,
                            timestamp=json_data.get("timestamp", ""),
                            text=message,
                        ),
                        UserStoppedSpeakingFrame(),
                    ])
                return
            
            # Unknown message type
            logger.warning(f"⚠️ [Data] Unknown message type: {msg_type}")
            
        except json.JSONDecodeError:
            # Might be binary audio data
            logger.debug(f"📦 [Data] Binary data from {p_id}: {len(data)} bytes")
        except Exception as e:
            logger.error(f"❌ [Data] Error processing message: {e}")
            await _send_error(transport, p_id, "PROCESSING_ERROR", str(e))


async def _handle_barge_in(transport, task, data, participant_id):
    """Handle barge-in/interruption request."""
    reason = data.get("reason", "unknown")
    detected_word = data.get("detectedWord")
    
    logger.info(f"🛑 [BargeIn] From {participant_id}: {reason} (word: {detected_word})")
    
    # Send interruption frame to stop TTS
    await task.queue_frame(InterruptionFrame())
    
    # Send acknowledgment
    await _send_status(transport, participant_id, "interrupted", {
        "reason": reason,
        "detectedWord": detected_word,
    })


async def _handle_user_text(transport, task, data, participant_id, tts=None, llm=None, context=None):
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
    metadata = data.get("metadata", {})
    message_id = data.get("messageId", _generate_message_id())
    timestamp = data.get("timestamp", "")
    
    if not text:
        logger.warning(f"⚠️ [Text] Empty message from {participant_id}")
        return
    
    logger.info(f"💬 [Text] From {participant_id}: {text[:50]}... (id: {message_id})")
    
    # Step 1: Send acknowledgment that message was received
    # NOTE: We do NOT call tts.cancel() directly here to avoid orphaned InterruptionFrames.
    # The InterruptionFrame queued below will propagate through the pipeline and reach TTS
    # via the proper frame processing chain, ensuring frame completion tracking works.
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
            logger.debug(f"📤 [Text] Sent acknowledgment for {message_id}")
    except Exception as e:
        logger.warning(f"⚠️ [Text] Failed to send acknowledgment: {e}")
    
    # Step 3: Queue frames for LLM processing via pipeline
    # Using TranscriptionFrame bypasses STT and goes directly to LLM
    # The pipeline flow: TranscriptionFrame → UserAggregator → LLM → TTS → Output
    logger.debug(f"🔄 [Text] Queuing for LLM processing via pipeline")
    
    await task.queue_frames([
        InterruptionFrame(),           # Stop any ongoing TTS
        UserStartedSpeakingFrame(),    # Signal start of user input
        TranscriptionFrame(            # The actual text (bypasses STT)
            user_id=participant_id,
            timestamp=timestamp or str(time.time() * 1000),
            text=text,
        ),
        UserStoppedSpeakingFrame(),    # Signal end of user input
    ])
    
    logger.info(f"✅ [Text] Queued message for processing: {message_id}")


async def _handle_audio_control(transport, task, data, participant_id):
    """Handle audio stream control messages."""
    msg_type = data.get("type")
    
    logger.debug(f"🎤 [Audio] {msg_type} from {participant_id}")
    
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
        # Access local_participant through _client.room
        if hasattr(transport, "_client") and transport._client and transport._client.room:
            await transport._client.room.local_participant.publish_data(
                pong_payload.encode('utf-8'),
                reliable=True
            )
        else:
            logger.warning(f"⚠️ [Ping] Transport not connected, skipping pong")
    except Exception as e:
        logger.error(f"❌ [Ping] Failed to send pong: {e}")


async def _handle_config_update(transport, data, participant_id, keyword_interrupter):
    """Handle configuration updates."""
    feature = data.get("feature")
    enabled = data.get("enabled")
    
    logger.info(f"⚙️ [Config] Update from {participant_id}: {feature} = {enabled}")
    
    if feature == "wake_word" and keyword_interrupter:
        # Update keyword interrupter settings
        pass  # Implementation depends on keyword_interrupter API
    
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
        # Access local_participant through _client.room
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
        # Access local_participant through _client.room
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
    """
    Clean shutdown of the agent when room is empty.
    
    Waits for a grace period to allow participants to reconnect before shutting down.
    This prevents immediate shutdown when a user accidentally closes their browser.
    
    Args:
        transport: The LiveKit transport
        task: The pipeline task
        running_task: The current asyncio task
        user_reconnection_grace_period_secs: Seconds to wait before shutdown (default: 300)
    """
    logger.info(f"⏳ [Shutdown] Waiting {user_reconnection_grace_period_secs}s for reconnection...")
    
    try:
        # Wait for grace period, checking if participants rejoin
        for i in range(user_reconnection_grace_period_secs):
            await asyncio.sleep(1)
            remaining = len(getattr(transport, "_remote_participants", {}))
            if remaining > 0:
                logger.info(f"✅ [Shutdown] Cancelled - {remaining} participant(s) reconnected")
                return  # Abort shutdown
        
        logger.info("💀 [Shutdown] Grace period elapsed - starting clean shutdown...")
        
        # Clear metadata to signal disconnect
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
            
            # Voice Activity Detection
            vad_enabled=False,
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
    
    # Shared state for interruption coordination
    speaking_state = {"is_speaking": False}
    
    # STT Service
    stt = SenseVoiceSTTService(
        url=stt_url,
        speaking_state=speaking_state
    )
    
    # LLM Service
    llm = OpenAILLMService(
        base_url=llm_url,
        api_key="sk-placeholder",
        model="Qwen/qwen2.5-coder-14b-instruct",
        timeout=30.0,
        max_retries=3
    )
    
    # TTS Service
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
    # Create LLM Context
    # -------------------------------------------------------------------------
    context = LLMContext([{"role": "system", "content": SYSTEM_PROMPT}])
    context_aggregators = LLMContextAggregatorPair(context)
    user_aggregator = context_aggregators.user()
    assistant_aggregator = context_aggregators.assistant()
    
    # -------------------------------------------------------------------------
    # Create Transport
    # -------------------------------------------------------------------------
    transport = create_transport(url, token, room_name, vad_params)
    
    # -------------------------------------------------------------------------
    # Create KeywordInterrupter (Barge-In)
    # -------------------------------------------------------------------------
    # KeywordInterrupter detects keywords like "stop" and triggers immediate
    # TTS interruption for low-latency barge-in functionality.
    # It's placed BEFORE STT in the pipeline for fastest response.
    keyword_interrupter_enabled = os.getenv("KEYWORD_BARGE_IN_ENABLED", "true").lower() == "true"
    keyword_interrupter = None
    
    if keyword_interrupter_enabled:
        try:
            keyword_interrupter = KeywordInterrupter(
                input_sample_rate=16000,  # LiveKit transport uses 16kHz
            )
            logger.info("🎯 [KeywordInterrupter] Enabled - barge-in active")
        except Exception as e:
            logger.warning(f"⚠️ [KeywordInterrupter] Failed to initialize: {e}")
            keyword_interrupter = None
    else:
        logger.info("🔇 [KeywordInterrupter] Disabled via configuration")
    
    # -------------------------------------------------------------------------
    # Build Pipeline
    # -------------------------------------------------------------------------
    # Pipeline order:
    #   Transport Input → KeywordInterrupter → STT → User Aggregator → LLM → TTS → Transport Output → Assistant Aggregator → ChatPublisher
    # The KeywordInterrupter is placed BEFORE STT to enable low-latency barge-in
    # ChatPublisher captures responses and publishes to chat history
    
    # Create chat response publisher
    chat_publisher = ChatResponsePublisher(transport)
    
    pipeline_processors = [
        transport.input(),      # 1. Receive user audio
    ]
    
    # Add KeywordInterrupter if enabled (before STT for low-latency barge-in)
    if keyword_interrupter:
        pipeline_processors.append(keyword_interrupter)
    
    # Add remaining processors
    pipeline_processors.extend([
        stt,                    # 2. Speech-to-text
        user_aggregator,        # 3. Aggregate user text
        llm,                    # 4. Generate response
        tts,                    # 5. Text-to-speech
        transport.output(),     # 6. Send audio to user
        assistant_aggregator,   # 7. Aggregate assistant text
        chat_publisher,         # 8. Publish responses to chat history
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
            idle_timeout_secs=0,  # Never timeout
        ),
    )
    
    # -------------------------------------------------------------------------
    # Register Event Handlers
    # -------------------------------------------------------------------------
    register_event_handlers(transport, task, running_task, tts=tts, llm=llm, context=context, keyword_interrupter=keyword_interrupter)
    
    # -------------------------------------------------------------------------
    # Run Pipeline
    # -------------------------------------------------------------------------
    try:
        # Queue StartFrame to initialize transport media tracks
        await task.queue_frame(StartFrame())
        logger.info("▶️ [Pipeline] Starting...")
        return await runner.run(task)
    except asyncio.CancelledError:
        logger.info("🔌 [Pipeline] Cancelled")
    except Exception as e:
        logger.error(f"❌ [Pipeline] Error: {e}")
        raise
