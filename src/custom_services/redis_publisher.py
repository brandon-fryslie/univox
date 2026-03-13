import os
import json
import redis
from loguru import logger
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import Frame, TTSAudioRawFrame, LLMFullResponseEndFrame

class RedisTelemetryPublisher(FrameProcessor):
    def __init__(self):
        super().__init__()
        # Connect to the Redis container on the Docker network
        self.redis_client = redis.Redis(
            host=os.getenv("REDIS_HOST", "univox-redis"), 
            port=int(os.getenv("REDIS_PORT", 6379)), 
            db=0
        )
        self.queue_name = os.getenv("REDIS_EVAL_QUEUE", "audio_eval_queue")
        self.audio_buffer = bytearray()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        
        # Accumulate the agent's voice
        if isinstance(frame, TTSAudioRawFrame):
            self.audio_buffer.extend(frame.audio)
        
        # When the agent finishes its sentence, push the audio to Redis
        elif isinstance(frame, LLMFullResponseEndFrame):
            if len(self.audio_buffer) > 0:
                try:
                    payload = {
                        "audio_hex": self.audio_buffer.hex(),
                        "sample_rate": 24000
                    }
                    self.redis_client.rpush(self.queue_name, json.dumps(payload))
                    logger.debug("📡 [Telemetry] Pushed audio to Redis for ASPR evaluation")
                except Exception as e:
                    logger.error(f"❌ [Telemetry] Redis push failed: {e}")
                finally:
                    self.audio_buffer = bytearray()
        
        await self.push_frame(frame, direction)
