# agent.py
import os
import sys
from loguru import logger
from dotenv import load_dotenv
# Load .env file
load_dotenv()
import socket
from urllib.parse import urlparse
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.transports.livekit.transport import LiveKitTransport, LiveKitParams

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response import LLMUserAggregatorParams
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
    OutputTransportMessageUrgentFrame
)

# Add the parent directory to Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Now you can import from custom_services
from custom_services import stt_sensevoice, tts_cosyvoice
# Or import specific functions/classes
from custom_services.stt_sensevoice import SenseVoiceSTTService
from custom_services.tts_cosyvoice import CosyVoiceTTSService

class CheckpointLogger(FrameProcessor):
    async def process_frame(self, frame, direction):
        f_name = type(frame).__name__
        try:
            # 🟢 This is the "Golden Frame" - if you see this, the LLM is being called
            if f_name in ["LLMMessagesFrame", "LLMContextFrame"]:
                messages = getattr(frame, 'messages', [])
                logger.warning(f"🤖 [AGGREGATOR -> LLM] Calling model with {len(messages)} messages")

            elif isinstance(frame, TranscriptionFrame):
                logger.info(f"📄 [====STT -> AGGREGATOR] Text detected: '{frame.text}'")

            elif isinstance(frame, UserStartedSpeakingFrame):
                logger.info(f"🟢 [====USER START SPEAKING] ID: {id(frame)}")

            elif isinstance(frame, UserStoppedSpeakingFrame):
                logger.info(f"🛑 [====USER STOP SPEAKING] ID: {id(frame)}")

            elif isinstance(frame, StartFrame):
                logger.info(f"🟢 [====START FRAME] ID: {id(frame)}")

            elif isinstance(frame, StopFrame):
                logger.info(f"🛑 [====STOP FRAME] ID: {id(frame)}")

            elif isinstance(frame, UserAudioRawFrame):
                pass

            elif isinstance(frame, OutputTransportMessageUrgentFrame):
                pass
            
            else:
                messages = getattr(frame, 'messages', [])
                logger.info(f"🟢 [====WHOSE FRAME] : {f_name} with {len(messages)} messages")
        except Exception as e:
            # We don't want the logger to ever crash the main pipeline
            logger.error(f"❌ Logger internal error: {e}")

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
    stt = SenseVoiceSTTService(url=stt_url, speaking_state=speaking_state)
    # Try adding explicit timeout and retry settings
    llm = OpenAILLMService(
        base_url=llm_url,
        api_key="sk-placeholder",
        model="Qwen/qwen2.5-coder-14b-instruct",
        timeout=30.0,  # Add timeout
        max_retries=3  # Add retries
    )
    tts = CosyVoiceTTSService(api_url=tts_url, speaking_state=speaking_state)

    # 4. VAD Configuration (choose based on your needs)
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

    # --- 🎙️ VAD PRESETS ---
    vad_params = vad_presets.get(environment, vad_presets["balanced"])
    logger.info(f"🎙️ VAD Profile: {environment}")
    
    # Create the VAD Analyzer with your preset
    vad_analyzer = SileroVADAnalyzer(
        sample_rate=16000,
        params=vad_params
    )
    
    # Create the VAD Processor (This replaces the aggregator param)
    # This processor monitors the audio and tells the aggregators when to start/stop
    vad_processor = VADProcessor(vad_analyzer=vad_analyzer)

    # 5. Create the Universal Context and Pair
    context = LLMContext([{"role": "system", "content": "You are Univox."}])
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
            
            # Audio Output
            audio_out_enabled=True,
            audio_out_sample_rate=24000,     # Match your TTS output (CosyVoice)
            audio_out_channels=1,
            
            # Voice Activity Detection
            vad_enabled=False,
            vad_analyzer=SileroVADAnalyzer(params=vad_params),
            vad_audio_passthrough=True,

            # # Add a buffer to ensure pipeline is ready
            # audio_in_buffer_size=1024,  # Small buffer
            # audio_in_delay=0.1,  # 100ms delay
            
            # Optional: Transcription
            # transcription_enabled=True,
        )
    )

    # Log LLM model info
    logger.info(f"✅ LLM Model in use: {llm.model_name}")

    # 7. Define the Pipeline
    pipeline = Pipeline([
        transport.input(),
        stt,
        user_aggregator,        # Receives TranscriptionFrame + UserStoppedSpeakingFrame
        llm,                     # Receives formatted messages
        tts,
        transport.output(),
        assistant_aggregator,        # 🟢 Tracks what the bot actually finished saying
        CheckpointLogger()
    ])

    # 8. Create a PipelineTask to run the pipeline
    task = PipelineTask(pipeline)
    runner = PipelineRunner()

    @llm.event_handler("on_llm_response_start")
    async def on_llm_start(service, frame):
        logger.info("🚀 LLM has started generating a response!")

    # OR a more generic one that works for most OpenAI-based services in 0.0.101:
    @llm.event_handler("on_llm_messages_update")
    async def on_messages(service, messages):
        logger.info(f"📨 LLM received {len(messages)} messages. Last: {messages[-1]['content']}")

    # VAD event handlers - must be registered after transport is created
    @transport.event_handler("on_user_started_speaking")
    async def on_user_started_speaking():
        speaking_state["speaking"] = True
        logger.info("👤 User started speaking")

    @transport.event_handler("on_user_stopped_speaking")
    async def on_user_stopped_speaking():
        speaking_state["speaking"] = False
        logger.info("👤 User stopped speaking")

    try:
        logger.info("▶️ Starting pipeline...")
        return await runner.run(task)
    except Exception as e:
        logger.error(f"❌ Pipeline error: {e}")
        raise
    finally:
        logger.info("🧹 Agent shutting down")
