# agent.py
import os
import sys
from loguru import logger

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.transports.livekit.transport import LiveKitTransport, LiveKitParams

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.processors.frame_processor import FrameProcessor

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
    AudioRawFrame,
    TranscriptionFrame,
    TextFrame,
    CancelFrame,
    InterruptionFrame,
    UserStoppedSpeakingFrame,
    LLMMessagesFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame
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
        await super().process_frame(frame, direction)
        f_name = type(frame).__name__
        try:
            # 🟢 This is the "Golden Frame" - if you see this, the LLM is being called
            if f_name in ["LLMMessagesFrame", "LLMContextFrame"]:
                logger.warning(f"🤖 [AGGREGATOR -> LLM] Calling model with {len(frame.messages)} messages")

            if isinstance(frame, TranscriptionFrame):
                logger.info(f"📄 [STT -> AGGREGATOR] Text detected: '{frame.text}'")
                
            if isinstance(frame, UserStoppedSpeakingFrame):
                logger.info(f"🛑 [STOP SIGNAL] ID: {id(frame)}")
        except Exception as e:
            # We don't want the logger to ever crash the main pipeline
            logger.error(f"❌ Logger internal error: {e}")
        
async def run_agent(url: str, token: str, room_name: str):
    """
    Main Pipecat agent function.
    
    Args:
        url: LiveKit server URL (e.g., wss://your-server.livekit.cloud)
        token: JWT token for this agent to join the room
        room_name: Name of the room to join
    """
    
    # 1. Get your service URLs from environment

    # Get host IP (works on Linux)
    import socket
    host_ip = socket.gethostbyname('host.docker.internal')

    stt_url = os.getenv("STT_SERVER_URL")
    # llm_url = os.getenv("LLM_SERVER_URL")
    llm_url = f"http://{host_ip}:8888"
    tts_url = os.getenv("TTS_SERVER_URL")
    
    logger.info(f"📡 STT: {stt_url}")
    logger.info(f"🤖 LLM: {llm_url}")
    logger.info(f"🔊 TTS: {tts_url}")
    

    # 2. Test LLM connection before starting
    import aiohttp
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(llm_url) as resp:
                if resp.status == 200:
                    logger.info(f"✅ LLM server is reachable at {llm_url}")
                else:
                    logger.error(f"❌ LLM server returned {resp.status}: {await resp.text()}")
    except Exception as e:
        logger.error(f"❌ Cannot connect to LLM server at {llm_url}: {e}")
        # Exit or use fallback

    logger.info(f"🎯 Starting Pipecat agent for room: {room_name}")
    
    # 3. Initialize your custom services
    stt = SenseVoiceSTTService(url=stt_url)
    # Try adding explicit timeout and retry settings
    llm = OpenAILLMService(
        base_url=llm_url,
        api_key="sk-placeholder",
        model="Qwen/qwen2.5-coder-14b-instruct",
        timeout=30.0,  # Add timeout
        max_retries=3  # Add retries
    )
    tts = CosyVoiceTTSService(api_url=tts_url)

        
    # ✅ 4. VAD Configuration (choose based on your needs)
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
    
    vad_params = vad_presets.get(environment, vad_presets["balanced"])
    logger.info(f"🎙️ VAD Profile: {environment}")
    
    # Create VAD analyzer
    vad_analyzer = SileroVADAnalyzer(
        sample_rate=16000,
        params=vad_params
    )
    
    # ✅ 5. Create LiveKit transport with url, token, room_name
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
            vad_analyzer=SileroVADAnalyzer(),
            vad_audio_passthrough=True,

            # # Add a buffer to ensure pipeline is ready
            # audio_in_buffer_size=1024,  # Small buffer
            # audio_in_delay=0.1,  # 100ms delay
            
            # Optional: Transcription
            # transcription_enabled=True,
        )
    )

    # Log LLM model info
    logger.info(f"LLM Model in use: {llm.model_name}")

    from typing import cast, Any, List
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": "You are a helpful voice assistant named Univox. Keep answers short."}
    ]

    # The context object owns the messages
    context = OpenAILLMContext([{"role": "system", "content": "You are Univox."}])
    # This cast ensures the aggregator is writing to the EXACT same list the LLM reads
    from typing import cast, Any, List
    shared_messages = cast(List[dict[Any, Any]], context.messages)
    user_aggregator = LLMUserResponseAggregator(shared_messages)
    assistant_aggregator = LLMAssistantResponseAggregator(shared_messages)

    # 2. Define the Pipeline
    pipeline = Pipeline([
        transport.input(),
        # CheckpointLogger(),
        stt,
        CheckpointLogger(),
        user_aggregator,        # Receives TranscriptionFrame + UserStoppedSpeakingFrame
        CheckpointLogger(),
        llm,                     # Receives formatted messages
        CheckpointLogger(),
        assistant_aggregator,    # Captures AI response
        # CheckpointLogger(),
        tts,
        # CheckpointLogger(),
        transport.output(),
        # CheckpointLogger(),
    ])

    # 9. Create a PipelineTask to run the pipeline
    task = PipelineTask(pipeline)
    runner = PipelineRunner()

    @llm.event_handler("on_llm_response_start")
    async def on_llm_start(service, frame):
        logger.info("🚀 LLM has started generating a response!")

    # OR a more generic one that works for most OpenAI-based services in 0.0.101:
    @llm.event_handler("on_llm_messages_update")
    async def on_messages(service, messages):
        logger.info(f"📨 LLM received {len(messages)} messages. Last: {messages[-1]['content']}")

    try:
        logger.info("▶️ Starting pipeline...")
        await runner.run(task)
        logger.info("✅ Pipeline completed successfully")
    except Exception as e:
        logger.error(f"❌ Pipeline error: {e}")
        raise
    finally:
        logger.info("🧹 Agent shutting down")