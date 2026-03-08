import audioop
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

        if isinstance(frame, TTSAudioRawFrame):
            try:
                # 16-bit PCM (2 bytes per sample). Scales the wave amplitude.
                attenuated_audio = audioop.mul(frame.audio, 2, self.multiplier)
                
                # Replace the original audio bytearray with the attenuated version
                frame.audio = attenuated_audio
            except Exception as e:
                logger.error(f"❌ [Volume Attenuator] Failed to attenuate audio: {e}")
        
        await self.push_frame(frame, direction)
