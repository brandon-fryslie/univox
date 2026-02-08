import asyncio
import os
import sys
from loguru import logger
from dotenv import load_dotenv

# Pipecat Imports
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.processors.aggregators.llm_response import LLMUserResponseAggregator
from pipecat.services.openai import OpenAILLMService, OpenAITTSService
from pipecat.transports.services.livekit import LiveKitTransport, LiveKitParams
from pipecat.vad.silero import SileroVADAnalyzer
from pipecat.services.ai_services import STTService

# Token Generation
import livekit.api

load_dotenv()

# Configure Logging
logger.remove()
logger.add(sys.stderr, level="DEBUG")

# ==========================================
# 🧠 CUSTOM SENSEVOICE WRAPPER (Placeholder)
# ==========================================
class MySenseVoiceSTT(STTService):
    def __init__(self):
        super().__init__()
        logger.info("SenseVoice Wrapper Initialized")

    async def run_stt(self, audio_stream):
        """
        Takes audio stream and yields text.
        """
        logger.info("Starting STT Stream processing...")
        async for frame in audio_stream:
            # frame.audio is raw bytes. 
            # In real implementation: text = self.model.transcribe(frame.audio)
            pass

# ==========================================
# 🚀 MAIN AGENT
# ==========================================
async def main():
    # 1. Transport Configuration
    # We initialize it empty, then connect manually later with a token
    transport = LiveKitTransport(
        options=LiveKitParams(
            audio_out_enabled=True,
            audio_in_enabled=True,
            camera_in_enabled=False,
        )
    )

    # 2. Services
    stt = MySenseVoiceSTT()
    
    # 🧠 THE BRAIN: Local Llama Server (Port 8888)
    llm = OpenAILLMService(
        api_key="dummy",
        model="qwen2.5-coder-14b",
        base_url="http://host.docker.internal:8888/v1" # <--- UPDATED PORT
    )

    # 🗣️ THE VOICE: OpenAI TTS
    tts = OpenAITTSService(api_key=os.getenv("OPENAI_API_KEY"), voice="alloy")
    
    # 👂 VAD
    vad = SileroVADAnalyzer()

    # Context
    messages = [
        {
            "role": "system",
            "content": "You are Univox. Answer briefly."
        }
    ]

    # 3. Build Pipeline
    pipeline = Pipeline(
        [
            transport.input(),   # Microphone
            vad,                 # Detect Voice
            stt,                 # SenseVoice (Your Custom Class)
            LLMUserResponseAggregator(messages),
            llm,                 # Qwen
            tts,                 # OpenAI TTS
            transport.output(),  # Speaker
        ]
    )

    # 4. Generate Token (Agent needs permission to join)
    async def get_token():
        api_key = os.getenv("LIVEKIT_API_KEY") or "devkey"
        api_secret = os.getenv("LIVEKIT_API_SECRET") or "secret"
        room_name = "univox-room"
        participant_name = "univox-agent"

        grant = livekit.api.VideoGrants(room_join=True, room=room_name, agent=True)
        token = livekit.api.AccessToken(api_key, api_secret) \
            .with_identity(participant_name) \
            .with_name(participant_name) \
            .with_grants(grant) \
            .with_ttl(3600)
        return token.to_jwt()

    # 5. Run
    task = PipelineTask(pipeline, params=PipelineTask.Params(allow_interruptions=True))
    runner = PipelineRunner()

    logger.info("Generating Token...")
    token = await get_token()

    logger.info(f"Connecting to LiveKit Room at {os.getenv('LIVEKIT_URL')}...")
    
    # Manually connect the transport using the generated token
    await transport.connect(
        url=os.getenv("LIVEKIT_URL") or "ws://univox-livekit:7880", 
        token=token
    )
    
    await runner.run(task)

if __name__ == "__main__":
    asyncio.run(main())