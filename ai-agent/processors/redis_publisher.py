import os
import json
import time # ⚡ FIX: Added missing time import
import redis.asyncio as redis 
from loguru import logger
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import Frame, TTSAudioRawFrame, LLMFullResponseEndFrame

class RedisTelemetryPublisher(FrameProcessor):
    def __init__(self):
        super().__init__()
        # Connect asynchronously to prevent pipeline freezing
        self.redis_client = redis.Redis(
            host=os.getenv("REDIS_HOST", "univox-redis"), 
            port=int(os.getenv("REDIS_PORT", 6379)), 
            db=0,
            decode_responses=True
        )
        self.queue_name = os.getenv("REDIS_EVAL_QUEUE", "audio_eval_queue")
        
        # The channel we will broadcast lifecycle events to
        self.pubsub_channel = os.getenv("REDIS_EVENT_CHANNEL", "univox:events")
        
        self.audio_buffer = bytearray()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        
        # Accumulate the agent's voice
        if isinstance(frame, TTSAudioRawFrame):
            self.audio_buffer.extend(frame.audio)
        
        # When the agent finishes its sentence, push and broadcast
        elif isinstance(frame, LLMFullResponseEndFrame):
            if len(self.audio_buffer) > 0:
                try:
                    # 1. Standard Queue Push for ASPR Evaluator
                    payload = {
                        "audio_hex": self.audio_buffer.hex(),
                        "sample_rate": 24000
                    }
                    await self.redis_client.rpush(self.queue_name, json.dumps(payload))
                    logger.debug("📡 [Telemetry] Pushed audio to Redis for ASPR evaluation")
                    
                    # 2. Pub/Sub Broadcast for Locust / Dashboards
                    event_payload = {
                        "event": "agent_turn_complete",
                        "timestamp_ms": int(time.time() * 1000)
                    }
                    await self.redis_client.publish(self.pubsub_channel, json.dumps(event_payload))
                    logger.debug("📢 [Telemetry] Broadcasted 'agent_turn_complete' to Pub/Sub")
                    
                except Exception as e:
                    logger.error(f"❌ [Telemetry] Redis push failed: {e}")
                finally:
                    self.audio_buffer = bytearray()
        
        await self.push_frame(frame, direction)