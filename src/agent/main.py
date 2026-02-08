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
from pipecat.services.openai import OpenAILLMService # We keep this to talk to Llama-Server
from pipecat.transports.services.livekit import LiveKitTransport, LiveKitParams
from pipecat.vad.silero import SileroVADAnalyzer
from pipecat.services.ai_services import STTService, TTSService # <--- Import TTSService
from pipecat.frames.data_frames import AudioFrame, TextFrame

# Token Generation
import livekit.api

load_dotenv()

# Configure Logging
logger.remove()
logger.add(sys.stderr, level="DEBUG")

# ==========================================
# 👂 CUSTOM STT: SenseVoice
# ==========================================
class MySenseVoiceSTT(STTService):
    def __init__(self):
        super().__init__()
        # Load model here: self.model = SenseVoiceSmall()
        logger.info("SenseVoice Wrapper Initialized")

    async def run_stt(self, audio_stream):
        """
        Takes raw audio stream -> Yields Text
        """
        logger.info("Starting STT Stream...")
        async for frame in audio_stream:
            # 1. Accumulate audio bytes if necessary (SenseVoice might need a chunk)
            audio_bytes = frame.audio 
            
            # 2. RUN INFERENCE (Placeholder)
            # text = self.model.transcribe(audio_bytes)
            # if text:
            #     yield TextFrame(text)
            pass 

# ==========================================
# 🗣️ CUSTOM TTS: CosyVoice
# ==========================================
class MyCosyVoiceTTS(TTSService):
    def __init__(self):
        super().__init__()
        # Load model here: self.model = CosyVoice()
        logger.info("CosyVoice Wrapper Initialized")

    async def run_tts(self, text: str):
        """
        Takes Text -> Yields Audio Frames
        """
        logger.debug(f"Generating TTS for: {text}")

        # 1. RUN INFERENCE (Placeholder)
        # raw_audio_bytes = self.model.inference(text)
        
        # 2. MOCK AUDIO (Silence for testing)
        # In reality, you stream bytes from CosyVoice here
        dummy_audio = bytes([0] * 16000) # 1 second of silence
        
        # 3. Yield AudioFrame back to the pipeline
        yield AudioFrame(dummy_audio, sample_rate=16000, num_channels=1)


# ==========================================
# 🚀 MAIN AGENT (NO OPENAI KEY NEEDED)
# ==========================================
async def main():
    # 1. Transport
    transport = LiveKitTransport(
        options=LiveKitParams(
            audio_out_enabled=True,
            audio_in_enabled=True,
            camera_in_enabled=False,
        )
    )

    # 2. Services (ALL LOCAL)
    stt = MySenseVoiceSTT()       # Your SenseVoice
    tts = MyCosyVoiceTTS()        # Your CosyVoice
    
    # Brain: Local Llama (via OpenAI Protocol)
    # We use "dummy" key because Llama-server ignores it.
    llm = OpenAILLMService(
        api_key="dummy", 
        model="qwen2.5-coder-14b",
        base_url="http://host.docker.internal:8888/v1"
    )
    
    vad = SileroVADAnalyzer()

    # Context
    messages = [
        {
            "role": "system",
            "content": "You are Univox, a local AI. Answer briefly."
        }
    ]

    # 3. Pipeline
    pipeline = Pipeline(
        [
            transport.input(),   # Microphone
            vad,                 # Detect Voice
            stt,                 # -> SenseVoice
            LLMUserResponseAggregator(messages),
            llm,                 # -> Qwen (Llama Server)
            tts,                 # -> CosyVoice
            transport.output(),  # Speaker
        ]
    )

    # 4. Generate Token (Boilerplate)
    async def get_token():
        api_key = os.getenv("LIVEKIT_API_KEY") or "devkey"
        api_secret = os.getenv("LIVEKIT_API_SECRET") or "secret"
        grant = livekit.api.VideoGrants(room_join=True, room="univox-room", agent=True)
        token = livekit.api.AccessToken(api_key, api_secret) \
            .with_identity("univox-agent") \
            .with_name("univox-agent") \
            .with_grants(grant)
        return token.to_jwt()

    # 5. Run
    task = PipelineTask(pipeline, params=PipelineTask.Params(allow_interruptions=True))
    runner = PipelineRunner()

    token = await get_token()
    
    # Connect
    await transport.connect(
        url=os.getenv("LIVEKIT_URL") or "ws://univox-livekit:7880", 
        token=token
    )
    
    await runner.run(task)

if __name__ == "__main__":
    asyncio.run(main())