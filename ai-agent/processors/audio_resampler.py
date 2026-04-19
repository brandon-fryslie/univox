import asyncio
from loguru import logger
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import Frame, TTSAudioRawFrame
from pipecat.audio.utils import create_stream_resampler

class AudioResamplerProcessor(FrameProcessor):
    """
    Plug-and-play Pipecat processor.
    Automatically upsamples/downsamples TTS audio to target sample rate (default 48000).
    """
    def __init__(self, target_sample_rate: int = 48000):
        super().__init__()
        self._target_sample_rate = target_sample_rate
        # ⚡ Uses Pipecat's built-in SoX stream resampler (C++ Native)
        self._resampler = create_stream_resampler()
        logger.info(f"🎛️ [AudioResampler] Initialized | Target: {target_sample_rate}Hz")
        
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        # ⚡ SURGICAL FIX: Allow Pipecat base class to handle lifecycle frames (Start/Stop/Cancel)
        await super().process_frame(frame, direction)
        
        # Intercept downstream TTS audio
        if isinstance(frame, TTSAudioRawFrame) and direction == FrameDirection.DOWNSTREAM:
            
            # Smart Pass-Through: If already 48kHz (like Opus), pass through (0 compute)
            if frame.sample_rate == self._target_sample_rate:
                await self.push_frame(frame, direction)
                return
                
            # Otherwise, efficiently resample the chunk
            # ⚡ FIX: Reverted to native await. Pipecat's resampler is already an async coroutine.
            resampled_bytes = await self._resampler.resample(
                frame.audio, 
                frame.sample_rate, 
                self._target_sample_rate
            )
            
            # Repackage the frame with corrected format
            new_frame = TTSAudioRawFrame(
                audio=resampled_bytes,
                sample_rate=self._target_sample_rate,
                num_channels=frame.num_channels
            )
            await self.push_frame(new_frame, direction)
            return
            
        await self.push_frame(frame, direction)
