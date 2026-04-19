import time
import webrtcvad
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import Frame, TTSAudioRawFrame, LLMFullResponseStartFrame, LLMFullResponseEndFrame, TTSStartedFrame

class OutputVADTruncator(FrameProcessor):
    # ⚡ FIX: Increased threshold from 400ms to 1500ms. 
    # 400ms is too aggressive and cuts off the audio during natural comma/period pauses!
    def __init__(self, sample_rate: int = 48000, aggressiveness: int = 3, max_trailing_silence_ms: int = 1500):
        super().__init__()
        self.vad = webrtcvad.Vad(aggressiveness)
        self.sample_rate = sample_rate
        self.frame_duration_ms = 30
        
        self.bytes_per_chunk = int((sample_rate * self.frame_duration_ms / 1000) * 2) 
        self.max_silence_chunks = max_trailing_silence_ms // self.frame_duration_ms
        
        self.last_audio_time = 0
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

        if isinstance(frame, (LLMFullResponseStartFrame, TTSStartedFrame)):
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
            current_time = time.time()
            
            # ⚡ FIX 1: Time-Gap Sentence Boundary Detection
            # Resets the guillotine for every new sentence the LLM thinks up.
            if current_time - self.last_audio_time > 0.5:
                self._reset_state()
            self.last_audio_time = current_time
            
            self.audio_buffer.extend(frame.audio)

            while len(self.audio_buffer) >= self.bytes_per_chunk:
                chunk = bytes(self.audio_buffer[:self.bytes_per_chunk])
                del self.audio_buffer[:self.bytes_per_chunk]

                try:
                    # ⚡ FIX 2: The Guillotine Lock
                    if self.is_truncated:
                        continue
                        
                    is_speech = self.vad.is_speech(chunk, self.sample_rate)
                    
                    if is_speech:
                        self.has_spoken = True
                        self.silence_streak = 0
                    elif self.has_spoken:
                        self.silence_streak += 1
                        
                    if self.silence_streak >= self.max_silence_chunks:
                        self.is_truncated = True
                        continue 
                    
                    # ⚡ FIX 3: Stop dropping leading silence. 
                    # Passes all frames until truncated so syllables are never clipped.
                    await self.push_frame(TTSAudioRawFrame(
                        audio=chunk, sample_rate=self.sample_rate, num_channels=1
                    ), direction)

                except Exception:
                    if not self.is_truncated:
                        await self.push_frame(TTSAudioRawFrame(
                            audio=chunk, sample_rate=self.sample_rate, num_channels=1
                        ), direction)
            return
            
        await self.push_frame(frame, direction)