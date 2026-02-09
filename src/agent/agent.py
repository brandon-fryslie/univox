# agent.py
import os
import sys
from loguru import logger

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.transports.services.livekit import LiveKitTransport, LiveKitParams
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.services.openai import OpenAILLMService

# Add the parent directory to Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Now you can import from custom_services
from custom_services import stt_sensevoice, tts_cosyvoice
# Or import specific functions/classes
from custom_services.stt_sensevoice import SenseVoiceSTTService
from custom_services.tts_cosyvoice import CosyVoiceTTSService

async def run_agent(url: str, token: str, room_name: str):
    """
    Main Pipecat agent function.
    
    Args:
        url: LiveKit server URL (e.g., wss://your-server.livekit.cloud)
        token: JWT token for this agent to join the room
        room_name: Name of the room to join
    """
    
    logger.info(f"🎯 Starting Pipecat agent for room: {room_name}")
    
    # 1. Get your service URLs from environment
    stt_url = os.getenv("STT_SERVER_URL")
    tts_url = os.getenv("TTS_SERVER_URL")
    llm_url = os.getenv("LLM_SERVER_URL")
    
    logger.info(f"📡 STT: {stt_url}")
    logger.info(f"🤖 LLM: {llm_url}")
    logger.info(f"🔊 TTS: {tts_url}")
    
    # 2. Initialize your custom services
    stt = SenseVoiceSTTService(url=stt_url)
    llm = OpenAILLMService(
        api_key="sk-no-key-required",  # Local server usually doesn't need key
        base_url=llm_url,
        model="qwen"
    )
    tts = CosyVoiceTTSService(api_url=tts_url)

        
    # ✅ VAD Configuration (choose based on your needs)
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
    
    
    # 3. ✅✅✅ CORRECT: Create LiveKit transport with url, token, room_name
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
            vad_enabled=True,
            vad_analyzer=SileroVADAnalyzer(),
            vad_audio_passthrough=True,
            
            # Optional: Transcription
            # transcription_enabled=True,
        )
    )
    
    # 4. Build the pipeline
    pipeline = Pipeline([
        transport.input(),   # Receive audio from LiveKit
        stt,                 # Audio → Text (SenseVoice)
        llm,                 # Text → Response (Qwen)
        tts,                 # Response → Audio (CosyVoice)
        transport.output(),  # Send audio back to LiveKit
    ])
    
    # 5. Run the pipeline
    task = PipelineTask(pipeline)
    runner = PipelineRunner()
    
    try:
        logger.info("▶️ Starting pipeline...")
        await runner.run(task)
        logger.info("✅ Pipeline completed successfully")
    except Exception as e:
        logger.error(f"❌ Pipeline error: {e}")
        raise
    finally:
        logger.info("🧹 Agent shutting down")