import asyncio
import os
import sys

from loguru import logger
from dotenv import load_dotenv

# ✅ 1. PIPECAT CORE
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask, PipelineParams
from pipecat.processors.aggregators.llm_response import LLMUserResponseAggregator
from pipecat.processors.frame_processor import FrameProcessor # <--- THE KEY FIX

# ✅ 2. SERVICES
from pipecat.services.openai.llm import OpenAILLMService 
from pipecat.services.tts_service import TTSService

# ✅ 3. TRANSPORT
try:
    from pipecat.transports.services.livekit import LiveKitTransport, LiveKitParams
except ImportError:
    from pipecat.transports.livekit import LiveKitTransport, LiveKitParams

# ✅ 4. VAD
from pipecat.audio.vad.silero import SileroVADAnalyzer

# ✅ 5. FRAMES
from pipecat.frames.frames import (
    Frame, 
    OutputAudioRawFrame, 
    InputAudioRawFrame, 
    TextFrame, 
    UserStartedSpeakingFrame, 
    UserStoppedSpeakingFrame
)

# Token Generation
import livekit.api

load_dotenv()

logger.remove()
logger.add(sys.stderr, level="DEBUG")

# ==========================================
# 👂 CUSTOM STT: SenseVoice (FrameProcessor Mode)
# ==========================================
class MySenseVoiceSTT(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.audio_buffer = bytearray()
        logger.info("SenseVoice Wrapper Initialized")

    async def process_frame(self, frame: Frame, direction):
        """
        Manually handle frames. Bypasses the 'async for' crash.
        """
        
        # 1. Accumulate Audio (While user is speaking)
        if isinstance(frame, InputAudioRawFrame):
            # Append raw bytes to our buffer
            self.audio_buffer.extend(frame.audio)
            
            # Note: We don't push the audio frame downstream because 
            # the LLM doesn't need to hear the raw buzzing.

        # 2. End of Speech (Triggered by VAD)
        elif isinstance(frame, UserStoppedSpeakingFrame):
            logger.info(f"User stopped speaking. Processing {len(self.audio_buffer)} bytes...")
            
            if len(self.audio_buffer) > 0:
                # --- [INSERT YOUR SENSEVOICE INFERENCE HERE] ---
                # text = self.model.transcribe(bytes(self.audio_buffer))
                
                # Mock Result for now:
                mock_text = "Hello Univox" 
                
                logger.info(f"STT Output: {mock_text}")
                await self.push_frame(TextFrame(mock_text), direction)
                
                # Clear buffer for next turn
                self.audio_buffer.clear()
            
            # Forward the event so other processors know speech stopped
            await self.push_frame(frame, direction)

        # 3. Pass everything else (System events, interruptions)
        else:
            await self.push_frame(frame, direction)

# ==========================================
# 🗣️ CUSTOM TTS: CosyVoice
# ==========================================
class MyCosyVoiceTTS(TTSService):
    def __init__(self):
        super().__init__()
        logger.info("CosyVoice Wrapper Initialized")

    async def run_tts(self, text: str):
        logger.debug(f"Speaking: {text}")
        
        # Placeholder Silence (1 second)
        dummy_audio = bytes([0] * 16000) 
        
        yield OutputAudioRawFrame(
            audio=dummy_audio, 
            sample_rate=16000, 
            num_channels=1
        )

# ==========================================
# 🚀 MAIN AGENT
# ==========================================
async def main():
    # 1. Transport
    transport = LiveKitTransport(
        params=LiveKitParams(
            audio_out_enabled=True,
            audio_in_enabled=True,
            camera_in_enabled=False,
            audio_out_sample_rate=16000, 
        )
    )

    # 2. Services
    stt = MySenseVoiceSTT()
    tts = MyCosyVoiceTTS()
    vad = SileroVADAnalyzer()
    
    # 3. Brain: Local Llama
    llm = OpenAILLMService(
        api_key="dummy", 
        model="qwen2.5-coder-14b",
        base_url="http://host.docker.internal:8888/v1"
    )

    messages = [
        {
            "role": "system",
            "content": "You are Univox. Answer briefly."
        }
    ]

    # 4. Pipeline
    pipeline = Pipeline(
        [
            transport.input(),   # Mic
            vad,                 # -> Emits UserStarted/StoppedSpeaking
            stt,                 # -> MySenseVoiceSTT (Buffers audio, emits Text on Stop)
            LLMUserResponseAggregator(messages),
            llm,                 # -> Qwen
            tts,                 # -> MyCosyVoiceTTS
            transport.output(),  # Speaker
        ]
    )

    # 5. Generate Token
    async def get_token():
        api_key = os.getenv("LIVEKIT_API_KEY") or "devkey"
        api_secret = os.getenv("LIVEKIT_API_SECRET") or "secret"
        grant = livekit.api.VideoGrants(room_join=True, room="univox-room", agent=True)
        token = livekit.api.AccessToken(api_key, api_secret) \
            .with_identity("univox-agent") \
            .with_name("univox-agent") \
            .with_grants(grant) \
            .to_jwt()
        return token

    # 6. Run
    task = PipelineTask(pipeline, params=PipelineParams(allow_interruptions=True))
    runner = PipelineRunner()

    logger.info("Generating Token...")
    token = await get_token()

    logger.info("Connecting to LiveKit...")
    await transport.connect(
        url=os.getenv("LIVEKIT_URL") or "ws://univox-livekit:7880", 
        token=token
    )
    
    await runner.run(task)

if __name__ == "__main__":
    asyncio.run(main())