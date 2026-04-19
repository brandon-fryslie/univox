import time
import os
from loguru import logger
from pipecat.frames.frames import TTSAudioRawFrame

# Safely import Pipecat's native ElevenLabs service
try:
    from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
except ImportError:
    logger.warning("⚠️ Could not import ElevenLabsTTSService. Ensure 'pipecat-ai[elevenlabs]' is installed.")
    ElevenLabsTTSService = None

if ElevenLabsTTSService:
    class DiagnosticElevenLabsTTS(ElevenLabsTTSService):
        """Wraps ElevenLabs to provide deep insights into API failures and stream health."""
        
        async def run_tts(self, text: str, *args, **kwargs):
            logger.debug(f"🔍 [ElevenLabs] Requesting audio for: '{text}'")
            try:
                start_time = time.time()
                chunk_count = 0
                total_bytes = 0
                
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
else:
    # Dummy class to throw a clean error if the module is missing but requested
    class DiagnosticElevenLabsTTS:
        def __init__(self, *args, **kwargs):
            raise ImportError("ElevenLabs module not installed. Run: uv pip install pipecat-ai[elevenlabs]")

def create_elevenlabs_tts():
    """Helper function to instantiate the diagnostic ElevenLabs TTS cleanly."""
    el_api_key = os.getenv("ELEVENLABS_API_KEY")
    if not el_api_key:
        raise ValueError("ELEVENLABS_API_KEY required for ElevenLabs TTS")

    return DiagnosticElevenLabsTTS(
        api_key=el_api_key,
        voice_id=os.getenv("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb"),
        model=os.getenv("ELEVENLABS_MODEL_ID", "eleven_turbo_v2_5"),
        stability=0.5,
        similarity_boost=0.75
    )