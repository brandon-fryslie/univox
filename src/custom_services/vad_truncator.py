import webrtcvad
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import Frame, TTSAudioRawFrame, LLMFullResponseStartFrame, LLMFullResponseEndFrame

class OutputVADTruncator(FrameProcessor):
    def __init__(self, sample_rate: int = 48000, aggressiveness: int = 3, max_trailing_silence_ms: int = 400):
        super().__init__()
        self.vad = webrtcvad.Vad(aggressiveness)
        self.sample_rate = sample_rate
        self.frame_duration_ms = 30
        
        self.bytes_per_chunk = int((sample_rate * self.frame_duration_ms / 1000) * 2) 
        self.max_silence_chunks = max_trailing_silence_ms // self.frame_duration_ms
        self._reset_state()

    def _reset_state(self):
        self.audio_buffer = bytearray()
        self.silence_streak = 0
        self.is_truncated = False
        self.has_spoken = False

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if direction != FrameDirection.DOWNSTREAM:
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, LLMFullResponseStartFrame):
            self._reset_state()
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, LLMFullResponseEndFrame):
            if not self.is_truncated and len(self.audio_buffer) > 0:
                await self.push_frame(TTSAudioRawFrame(
                    audio=bytes(self.audio_buffer), 
                    sample_rate=self.sample_rate, 
                    num_channels=1
                ), direction)
            self._reset_state()
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, TTSAudioRawFrame):
            self.audio_buffer.extend(frame.audio)

            while len(self.audio_buffer) >= self.bytes_per_chunk:
                chunk = bytes(self.audio_buffer[:self.bytes_per_chunk])
                del self.audio_buffer[:self.bytes_per_chunk]

                try:
                    is_speech = self.vad.is_speech(chunk, self.sample_rate)
                    
                    if is_speech:
                        self.has_spoken = True
                        self.silence_streak = 0
                        self.is_truncated = False # ⚡ FIX: Unlock the latch for the next sentence!
                    elif self.has_spoken:
                        self.silence_streak += 1
                        
                    if self.silence_streak >= self.max_silence_chunks:
                        self.is_truncated = True
                    
                    # ⚡ FIX: Only push if actively speaking and the latch is open
                    if not self.is_truncated and self.has_spoken:
                        await self.push_frame(TTSAudioRawFrame(
                            audio=chunk, sample_rate=self.sample_rate, num_channels=1
                        ), direction)

                except Exception:
                    # Fallback for malformed chunks
                    if not self.is_truncated:
                        await self.push_frame(TTSAudioRawFrame(
                            audio=chunk, sample_rate=self.sample_rate, num_channels=1
                        ), direction)
            return
            
        await self.push_frame(frame, direction)