import asyncio
import os
import sys
import warnings
import httpx
from typing import AsyncGenerator
from loguru import logger
from dotenv import load_dotenv

# Ensure /app is in path for imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
warnings.simplefilter("ignore")

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask, PipelineParams
from pipecat.services.tts_service import TTSService
from pipecat.frames.frames import (
    Frame, 
    StartFrame, 
    EndFrame, 
    CancelFrame, 
    TextFrame, 
    OutputAudioRawFrame
)
from pipecat.services.openai.llm import OpenAILLMService

try:
    from pipecat.transports.livekit.transport import LiveKitTransport, LiveKitParams
except ImportError:
    from pipecat.transports.services.livekit import LiveKitTransport, LiveKitParams

from src.custom_services.stt_sensevoice import SenseVoiceSTTService
from livekit.api import AccessToken, VideoGrants

load_dotenv()
logger.remove()
logger.add(sys.stderr, level="DEBUG")

class MyCosyVoiceTTS(TTSService):
    def __init__(self):
        super().__init__()
        logger.info("CosyVoice Wrapper Initialized")

    async def process_frame(self, frame: Frame, direction):
        # This log will prove if the STT service is successfully "talking" to the TTS
        logger.debug(f"🔍 TTS observed frame: {type(frame).__name__}")
        await super().process_frame(frame, direction)

    async def run_tts(self, text: str) -> AsyncGenerator[Frame, None]:
        """
        Convert text to speech and yield audio frames.
        
        Args:
            text: The text to convert to speech
            
        Returns:
            AsyncGenerator[Frame, None]: An async generator that yields audio frames
        """
        async def _generator():
            logger.success(f"🗣️ TTS Received Text: {text}")
            # Placeholder: Generate 1 second of silence
            dummy_audio = bytes([0] * 16000)
            yield OutputAudioRawFrame(audio=dummy_audio, sample_rate=16000, num_channels=1)
        
        return _generator()

async def main():
    # 1. LIVEKIT SETUP
    livekit_url = os.getenv("LIVEKIT_URL", "ws://univox-livekit:7880")
    api_key = os.getenv("LIVEKIT_API_KEY", "devkey")
    api_secret = os.getenv("LIVEKIT_API_SECRET", "secret")
    
    grant = VideoGrants(room_join=True, room="univox-room", agent=True)
    token = AccessToken(api_key, api_secret) \
        .with_identity("univox-agent") \
        .with_name("univox-agent") \
        .with_grants(grant) \
        .to_jwt()

    transport = LiveKitTransport(
        livekit_url, token, "univox-room", 
        LiveKitParams(audio_out_enabled=True, audio_in_enabled=True)
    )

    # 2. SERVICES
    patient_client = httpx.AsyncClient(timeout=httpx.Timeout(60.0), verify=False)

    stt = SenseVoiceSTTService()
    
    # Check if your version uses 'http_client' or 'client'
    llm = OpenAILLMService(
        api_key="dummy",
        base_url="http://172.17.0.1:8888/v1",
        model="qwen2.5-coder-14b",
        client=patient_client
    )

    tts = MyCosyVoiceTTS()

    # 3. PIPELINE
    pipeline = Pipeline([transport.input(), stt, tts, transport.output()])
    task = PipelineTask(pipeline, params=PipelineParams(allow_interruptions=True))
    runner = PipelineRunner()

    logger.info("🚀 Univox Agent Started (Direct Link Mode)")
    await runner.run(task)

if __name__ == "__main__":
    asyncio.run(main())