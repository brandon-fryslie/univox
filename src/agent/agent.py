# agent.py
import os
import sys
import json
import signal
from loguru import logger
from dotenv import load_dotenv
# Load .env file
load_dotenv()
import socket
import asyncio
from urllib.parse import urlparse
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.transports.livekit.transport import LiveKitTransport, LiveKitParams

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response import LLMUserAggregatorParams
from pipecat.processors.frame_processor import FrameDirection
try:
    # In cas pipecat <= 0.0.100
    from pipecat.processors.aggregators.llm_response import LLMContextAggregatorPair
except ImportError:
    from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair

# Import Context handlers
from pipecat.processors.aggregators.llm_response import (
    LLMUserResponseAggregator,
    LLMAssistantResponseAggregator
)

from pipecat.services.openai import OpenAILLMContext
from openai.types.chat import ChatCompletionMessageParam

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
    VADUserStoppedSpeakingFrame,
    OutputTransportMessageUrgentFrame,
    LLMFullResponseStartFrame,
    LLMFullResponseEndFrame,
    TTSSpeakFrame,
    TTSAudioRawFrame
)

# Add the parent directory to Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Now you can import from custom_services
from custom_services import stt_sensevoice, tts_cosyvoice
# Or import specific functions/classes
from custom_services.stt_sensevoice import SenseVoiceSTTService
from custom_services.tts_cosyvoice import CosyVoiceTTSService


class TransportMonitor(FrameProcessor):
    def __init__(self):
        super().__init__()
        logger.error("🔍 [TransportMonitor] Initialized and ready (VERIFY_RELOAD)")

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        # Log every single frame that enters the monitor
        logger.error(f"🔍 88888888888888[MONITOR_IN] Type: {type(frame).__name__} | Dir: {direction}")
        
        if isinstance(frame, (AudioRawFrame, TTSAudioRawFrame)):
            logger.error(f"🔊 666666666666666666666666... [MONITOR_AUDIO] {len(frame.audio)} bytes")
            
        await super().process_frame(frame, direction)

def is_host_available(url: str, timeout: int = 3) -> bool:
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.close()
        return True
    except (socket.timeout, socket.error):
        return False
    
async def run_agent(runner, url, token, room_name):
    """
    Main Pipecat agent function.
    """
    logger.info(f"🚀 Starting Agent | LiveKit URL: {url} | Room: {room_name}")

    running_task = asyncio.current_task()

    # 1. Get your service URLs from environment
    # Get host IP (works on Linux)
    
    llm_url = ""
    llm_local_url = os.getenv("LLM_LOCAL_SERVER_URL","---Please configure it in the .env---")
    llm_remote_url = os.getenv("LLM_REMOTE_SERVER_URL","---Please configure it in the .env---")

    stt_url = ""
    stt_local_url = os.getenv("STT_LOCAL_SERVER_URL","---Please configure it in the .env---")
    stt_remote_url = os.getenv("STT_REMOTE_SERVER_URL","---Please configure it in the .env---")

    tts_url = ""
    tts_local_url = os.getenv("TTS_LOCAL_SERVER_URL","---Please configure it in the .env---")
    tts_remote_url = os.getenv("TTS_REMOTE_SERVER_URL","---Please configure it in the .env---")

    # 2. Test LLM connection before starting
    if is_host_available(llm_local_url):
        llm_url = llm_local_url
    elif is_host_available(llm_remote_url):
        llm_url = llm_remote_url
    else:
        llm_url = llm_local_url
        logger.error(f"❌ Error: Could not resolve {llm_local_url} or {llm_remote_url}.")


    if is_host_available(stt_local_url):
        stt_url = stt_local_url
    elif is_host_available(stt_remote_url):
        stt_url = stt_remote_url
    else:
        logger.error(f"❌ Error: Could not resolve {stt_local_url} or {stt_remote_url}.")


    if is_host_available(tts_local_url):
        tts_url = tts_local_url
    elif is_host_available(tts_remote_url):
        tts_url = tts_remote_url
    else:
        logger.error(f"❌ Error: Could not resolve {tts_local_url} or {tts_remote_url}.")
        

    logger.info(f"📡 STT: {stt_url}")
    logger.info(f"🤖 LLM: {llm_url}")
    logger.info(f"🔊 TTS: {tts_url}")

    # Initialize shared speaking state (critical for interruption coordination)
    speaking_state = {"speaking": False}

    # 3. Initialize your custom services
    stt = SenseVoiceSTTService(
        url=stt_url,
        speaking_state=speaking_state
    )

    # Try adding explicit timeout and retry settings
    llm = OpenAILLMService(
        base_url=llm_url,
        api_key="sk-placeholder",
        model="Qwen/qwen2.5-coder-14b-instruct",
        timeout=30.0,  # Add timeout
        max_retries=3  # Add retries
    )

    # Enable local playback for troubleshooting even in remote mode
    enable_local_playback = os.getenv("TTS_ENABLE_LOCAL_PLAYBACK", "true").lower() == "true"
    tts = CosyVoiceTTSService(
        api_url=tts_url,
        speaking_state=speaking_state,
        enable_local_playback=enable_local_playback
    )

    # 4. VAD Configuration (choose based on your needs)
    # --- 🎙️ VAD PRESETS ---
    environment = os.getenv("VAD_PROFILE", "balanced")  # balanced, sensitive, strict
    vad_presets = {
        "balanced": VADParams(
            confidence=0.7,
            start_secs=0.2,
            stop_secs=0.8,
            min_volume=0.6,
        ),
        "sensitive": VADParams(
            confidence=0.5,
            start_secs=0.1,
            stop_secs=0.5,
            min_volume=0.4,
        ),
        "strict": VADParams(
            confidence=0.8,
            start_secs=0.3,
            stop_secs=1.0,
            min_volume=0.7,
        ),
        "patient": VADParams(
            confidence=0.7,
            start_secs=0.2,
            stop_secs=1.2,
            min_volume=0.6,
        ),
    }

    # --- 🎙️ VAD Params For SileroVADAnalyzer---
    vad_params = vad_presets.get(environment, vad_presets["balanced"])
    logger.info(f"🎙️ VAD Profile: {environment}")
    
    # 5. Create the Universal Context and Pair

    messages = [
        {
            "role": "system",
            "content": "You are a helpful LLM in a WebRTC call. "
            "Your goal is to demonstrate your capabilities in a succinct way. "
            "Your output will be spoken aloud, so avoid special characters that can't easily be spoken, such as emojis or bullet points. "
            "Respond to what the user said in a creative and helpful way.",
        },
    ]

    context = LLMContext([{
        "role": "system",
        "content": "Univox, you are a helpful LLM in a WebRTC call. "
        "Your goal is to demonstrate your capabilities in a succinct way. "
        "Your output will be spoken aloud, so avoid special characters that can't easily be spoken, such as emojis or bullet points. "
        "Respond to what the user said in a creative and helpful way.",
    }])
    context_aggregators = LLMContextAggregatorPair(context)
    user_aggregator = context_aggregators.user()
    assistant_aggregator = context_aggregators.assistant()

    # ✅ 6. Create LiveKit transport with url, token, room_name
    transport = LiveKitTransport(
        url=url,              # ✅ Required: LiveKit server URL
        token=token,          # ✅ Required: JWT token for this agent
        room_name=room_name,  # ✅ Required: Room to join
        params=LiveKitParams(
            # Audio Input
            audio_in_enabled=True,
            audio_in_sample_rate=16000,      # Match your STT requirements
            audio_in_channels=1,
            audio_in_passthrough = True,
            # audio_in_filter = None,
            # audio_in_stream_on_start = True,

            # Audio Output
            audio_out_enabled=True,
            audio_out_sample_rate=48000,     # Match your TTS output (CosyVoice)
            audio_out_channels=1,
            # audio_out_bitrate = 96000,
            # audio_out_10ms_chunks = 4,
            # audio_out_mixer =None,
            # audio_out_destinations = None,
            # audio_out_end_silence_secs = 2,

            # 🟢 Add this to force the standard audio format
            # not available ??
            # audio_out_codec=AudioCodec.OPUS if 'AudioCodec' in globals() else "OPUS",

            # Video Input

            # Video Output
            # video_out_enabled = False,
            # video_out_is_live = False,
            # video_out_width = 1024,
            # video_out_height = 768,
            # video_out_bitrate = 800000,
            # video_out_framerate = 30,
            # video_out_color_format = 'RGB',
            # video_out_codec = None,
            # video_out_destinations = None,
            # video_out_end_silence_secs = 2

            # Camera Input
            # camera_in_enabled = False,
            # camera_in_width = 1024,
            # camera_in_height = 768,
            # camera_in_bitrate = 800000,
            # camera_in_framerate = 30,
            # camera_in_color_format = 'RGB',

            # Camera Output
            # camera_out_enabled = False,
            # camera_out_is_live = False,
            # camera_out_width = 1024,
            # camera_out_height = 768,
            # camera_out_bitrate = 800000,
            # camera_out_framerate = 30,
            # camera_out_color_format = 'RGB',

            # Voice Activity Detection
            vad_enabled=False,
            # vad_audio_passthrough=True,
            vad_analyzer=SileroVADAnalyzer(params=vad_params), # Use the presets 
            # turn_analyzer = None,
        )
    )

    # =================================================================================
    # Callback for the Agent
    @transport.event_handler("on_connected")
    async def on_connected(transport):
        p_id = getattr(transport, "participant", "Agent")
        logger.info(f" 🤖🤖🤖🤖🤖🤖 >>>>>>>>>>>>>>> [CONNECTED] Agent: {p_id} has joined the room.")
        await transport.set_metadata(json.dumps({
            "is_bot": True,
            "role": "assistant",
            "can_speak": True,
            "features": ["audio", "transcription"]
        }))
        # await transport.unmute_participant(p_id)

    # Callback for the Agent
    @transport.event_handler("on_disconnected")
    async def on_disconnected(transport):
        p_id = getattr(transport, "participant", "Agent")
        logger.info(f"🔌 🤖🤖🤖🤖🤖🤖 >>>>>>>>>>>>>>> [DISCONNECTED] gent: {p_id} has left the room.")

    # =================================================================================
    # Called when a participant joins the room.
    @transport.event_handler("on_participant_connected")
    async def on_participant_connected(transport, participant):
        p_id = participant if isinstance(participant, str) else getattr(participant, "identity", "N/A")
        remote_participants = getattr(transport, "_remote_participants", {})
        p_obj = remote_participants.get(p_id)# Since we only have a string, we have to find the Name in the cache
        p_name = "N/A"
        remote_ps = getattr(transport, "_remote_participants", {})
        if p_id in remote_ps:
            p_name = getattr(remote_ps[p_id], "name", "N/A")
        logger.info(f"🤝 >>>>>>>>>>>>>>> [PARTICIPANT CONNECTED] Participant: {p_id}, Name: {p_name} has join the room.")
        # nudge the metadata
        try:
            await transport.set_metadata(json.dumps({"is_bot": True, "role": "assistant"}))
            logger.info(f"🟢 >>>>>>>>>>>>>>> Successfully set metadata for {p_id}")
        except Exception as e:
            logger.info(f"⚠️ >>>>>>>>>>>>>>> Failed to set metadata for {p_id}: {e}")

    # Called when a participant leaves the room.
    @transport.event_handler("on_participant_disconnected")
    async def on_participant_disconnected(transport, participant):
        p_id = participant if isinstance(participant, str) else getattr(participant, "identity", "N/A")
        p_name = getattr(participant, "name", "N/A")
        logger.info(f"🤝 >>>>>>>>>>>>>>> [PARTICIPANT DISCONNECTED] Participant: {p_id} | Name: {p_name} has left the room.")# Use the internal dictionary to see who is left
        # In 0.0.101, this is where the 'Source of Truth' lives
        remaining_count = len(getattr(transport, "_remote_participants", {}))
        logger.info(f"🏃 Participant left. Remaining: {remaining_count}")
        if remaining_count == 0:
            logger.info("🚪 >>>>>>>>>>>>>>> ROOM EMPTY. FORCING SHUTDOWN. <<<")
            # 1. Force LiveKit to drop the connection immediately
            # This kills the 'Zombie' session on the server
            await transport.set_metadata(json.dumps({}))
            if hasattr(transport, "_client") and transport._client.room:
                await transport._client.room.disconnect()
            # 2. Kill the running_task we captured at the top
            # This stops the "audio not received" loop instantly
            if running_task:
                running_task.cancel()
            # 3. Await the task cancellation (Crucial in 0.0.101)
            await task.cancel()
            # 3. THE NUCLEAR OPTION:
            # This stops EVERYTHING. No more "audio not received" warnings.
            # The process exits, the container stops, and the room is 100% clean.
            logger.info("💀 Finalizing process exit...")
            os._exit(0)

    # Called when the first participant joins.
    @transport.event_handler("on_first_participant_joined")
    async def on_first_participant_joined(transport, participant, *args):

        # This fires only for the very first human
        p_id = participant if isinstance(participant, str) else getattr(participant, "identity", "N/A")
        p_name = getattr(participant, "name", "N/A")
        logger.info(f"🥇 >>>>>>>>>>>>>>> [FIRST JOINED] First Participant ID: {p_id} has joined the room.")
        await asyncio.sleep(1)
        await transport.unmute_participant(p_id)
        # 🟢 GREETING TRIGGER
        # We push a TextFrame into the pipeline. 
        # This flows: TextFrame -> LLM (optional) -> TTS -> User's Ears
        # If you haven't published your audio track yet, this is the final 'Kick'
        await task.queue_frame(StartFrame())
        await task.queue_frame(TextFrame("Hello! I am Univox. How can I help you today?"))

    # =================================================================================
    # Called when an audio track is subscribed.
    @transport.event_handler("on_audio_track_subscribed")
    async def on_audio_track_subscribed(transport, track, publication=None, participant=None):
        # Now we know why these 4 exist!
        # 1. transport (added by the event system)
        # 2. track (from publication.track)
        # 3. publication (from the loop)
        # 4. participant (looked up via participant_id)
        # 🟢 This signature has exactly 4 positional arguments to match the 4 sent by the SDK.
        # Declare variables from the objects
        # t_id = getattr(track, "sid", "N/A")
        p_id = participant if isinstance(participant, str) else getattr(participant, "identity", "N/A")
        p_name = getattr(participant, "name", "N/A")
        logger.info(f"👂 >>>>>>>>>>>>>>> [AUDIO SUBSCRIBED] From: {p_id}")

    # Called when an audio track is subscribed.
    @transport.event_handler("on_audio_track_unsubscribed")
    async def on_audio_track_unsubscribed(transport, track, publication=None, participant=None):
        p_id = participant if isinstance(participant, str) else getattr(participant, "identity", "N/A")
        logger.info(f"🔇 >>>>>>>>>>>>>>> [AUDIO UNSUBSCRIBED] From: {p_id}")

    # Called when an audio track is subscribed.
    @transport.event_handler("on_video_track_subscribed")
    async def on_video_track_subscribed(transport, track, publication=None, participant=None):
        p_id = participant if isinstance(participant, str) else getattr(participant, "identity", "N/A")
        logger.info(f"👀 >>>>>>>>>>>>>>> [VIDEO SUBSCRIBED] From: {p_id}")

    # Called when an audio track is unsubscribed.
    @transport.event_handler("on_video_track_unsubscribed")
    async def on_video_track_unsubscribed(transport, track, publication=None, participant=None):
        p_id = participant if isinstance(participant, str) else getattr(participant, "identity", "N/A")
        logger.info(f"🙈 >>>>>>>>>>>>>>> [VIDEO UNSUBSCRIBED] Lost camera from: {p_id}")

    # Register an event handler to receive data from the participant via text chat
    # in the LiveKit room. This will be used to as transcription frames and
    # interrupt the bot and pass it to llm for processing and
    # then pass back to the participant as audio output.
    @transport.event_handler("on_data_received")
    async def on_data_received(transport, data, participant):
        p_id = participant if isinstance(participant, str) else getattr(participant, "identity", "N/A")
        # Attempting to decode the bytes payload
        try:
            content = data.decode('utf-8') if isinstance(data, bytes) else str(data)
        except:
            content = "[Binary Data]"
            
        logger.info(f"📨 >>>>>>>>>>>>>>> [DATA RECEIVED] From: {p_id} | Content: {content}")
        
        # 2. Extract the payload
        try:
            # data usually arrives as bytes in 0.0.101
            payload = data.decode('utf-8') if isinstance(data, bytes) else data
            json_data = json.loads(payload)
            
            logger.info(f"📨 [DATA] Processing message from {p_id}: {json_data.get('message', '')}")

            # 3. Queue the sequence of frames
            # We use a list with queue_frames (plural) for atomic delivery
            await task.queue_frames(
                [
                    # Stops the bot if it's currently talking
                    InterruptionFrame(), 
                    # Signals the VAD/State machine that 'speech' has begun
                    UserStartedSpeakingFrame(),
                    # Injects the actual text for the LLM/Context to 'see'
                    TranscriptionFrame(
                        user_id=p_id,
                        timestamp=json_data.get("timestamp", ""),
                        text=json_data.get("message", ""),
                    ),
                    # Signals that the 'speech' turn is over
                    UserStoppedSpeakingFrame(),
                ],
            )
            
        except json.JSONDecodeError:
            logger.error(f"❌ Failed to parse JSON data from {p_id}: {data}")
        except Exception as e:
            logger.error(f"❌ Error in on_data_received: {e}")

    # 7. Define the Pipeline
    pipeline = Pipeline([
        transport.input(),         # 1. Listen to User
        stt,                       # 2. Audio -> Text
        user_aggregator,           # 3. User Text -> History
        llm,                       # 4. Generate Response
        tts,                       # 5. Text -> Audio (Real-time Paced)
        TransportMonitor(),        # ✅ Add this to see if data is actually flowing
        transport.output(),        # 6. Send Audio to LiveKit
        assistant_aggregator,      # 7. ✅ Move here! Bot Text -> History
    ])
    logger.info(f"🔗 Pipeline constructed with processors: {pipeline.processors}")

    # 8. Create a PipelineTask to run the pipeline
    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
        # 🟢 Increase this! Default is often too short.
        # 0 means it will never time out while waiting.
        idle_timeout_secs=0,
    )
    try:
        # By queuing the StartFrame BEFORE we run, the Transport initializes 
        # its media tracks immediately. This prevents the "Idle Media" timeout 
        # that is causing the 18-second disconnect.
        await task.queue_frame(StartFrame())
        logger.info("▶️ Starting pipeline...")
        return await runner.run(task)
    except asyncio.CancelledError:
        logger.info("🔌 Agent task was cancelled. Room cleared.")
    except Exception as e:
        logger.error(f"❌ Pipeline error: {e}")
        raise
    finally:
        # We already have os._exit(0) in the handler, 
        # but this is for unexpected crashes.
        logger.info("🧹 Agent shutting down")
