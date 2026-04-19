import numpy as np
from loguru import logger
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import Frame, TTSAudioRawFrame

class VolumeAttenuator(FrameProcessor):
    def __init__(self, multiplier: float = 0.8):
        super().__init__()
        self.multiplier = multiplier
        logger.info(f"🔈 [Volume Attenuator] Initialized with multiplier: {self.multiplier}")

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, TTSAudioRawFrame) and direction == FrameDirection.DOWNSTREAM:
            try:
                # 1. Unpack bytes to explicit 16-bit integers
                audio_np = np.frombuffer(frame.audio, dtype=np.int16)
                
                # 2. Apply float multiplier
                audio_scaled = audio_np * self.multiplier
                
                # 3. ⚡ FIX: Strictly clip to PCM boundaries to prevent integer wraparound (static)
                audio_clipped = np.clip(audio_scaled, -32768, 32767)
                
                # 4. Cast safely back to int16 and repack to bytes
                attenuated_bytes = audio_clipped.astype(np.int16).tobytes()
                
                # 5. ⚡ FIX: Create a NEW frame instead of mutating the active frame in-place
                new_frame = TTSAudioRawFrame(
                    audio=attenuated_bytes,
                    sample_rate=frame.sample_rate,
                    num_channels=frame.num_channels
                )
                await self.push_frame(new_frame, direction)
                return
            except Exception as e:
                logger.error(f"❌ [Volume Attenuator] Failed to attenuate audio: {e}")
        
        await self.push_frame(frame, direction)
