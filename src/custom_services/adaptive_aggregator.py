import time
import re
from loguru import logger

from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import (
    Frame,
    TextFrame,
    CancelFrame,
    InterruptionFrame,
    LLMFullResponseStartFrame,
    LLMFullResponseEndFrame
)

class AdaptiveSentenceAggregator(FrameProcessor):
    def __init__(self):
        super().__init__()
        self._buffer = ""
        self._last_token_time = time.time()
        
        logger.info("🧠 [Adaptive SBD] Initialized | Pure Grammar (Full Sentences)")
        
        # 1. Abbreviation Shield
        titles = r"(?<!\bMr)(?<!\bDr)(?<!\bMs)(?<!\bMrs)(?<!\bSt)(?<!\bMt)(?<!\bProf)"
        
        # 2. Hard Boundaries (Terminal Punctuation)
        self.hard_pattern = re.compile(f'{titles}(?:[.!?]+(?=\\s)|[。！？]+)')
        self.hard_pattern_no_space = re.compile(f'{titles}(?:[.!?]+|[。！？]+)$')
        
        # 3. Prosody Smoother: Strips soft punctuation to prevent robotic breaths
        self.smoother_pattern = re.compile(r'(?:(?<!\d)[,:;]+(?!\d)|[，；：]+)')
        
        # 4. Parentheses Purge: Removes text inside brackets
        self.bracket_pattern = re.compile(r'\s*\([^)]*\)')

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, TextFrame):
            self._buffer += frame.text
            self._last_token_time = time.time()
            
            while True:
                # ⚡ PURE GRAMMAR: Only search for Terminal Punctuation
                hard_matches = list(self.hard_pattern.finditer(self._buffer))
                split_index = -1
                
                if hard_matches:
                    split_index = hard_matches[0].end()
                
                # ⚡ 2.5s STALL DETECTOR
                forced_stall = False
                if split_index == -1 and self._buffer:
                    if (time.time() - self._last_token_time) >= 2.5:
                        logger.debug("⏱️ [Adaptive SBD] LLM paused for >= 2.5s. Forcing flush.")
                        split_index = len(self._buffer)
                        forced_stall = True
                
                if split_index > 0:
                    sentence = self._buffer[:split_index]
                    self._buffer = self._buffer[split_index:]
                    
                    if sentence.strip():
                        # Clean the text for CosyVoice
                        smoothed = self.smoother_pattern.sub('', sentence)
                        smoothed = self.bracket_pattern.sub('', smoothed)
                        
                        # Safely append ellipsis ONLY if forced stall
                        if forced_stall and not self.hard_pattern_no_space.search(smoothed.strip()):
                            smoothed_sentence = smoothed.strip() + "..."
                        else:
                            smoothed_sentence = smoothed.strip()
                            
                        logger.info(f"🗣️ [TTS Queue] Yielding: '{smoothed_sentence}' (Original: '{sentence.strip()}')")
                        await self.push_frame(TextFrame(smoothed_sentence + " "), direction)
                else:
                    break
                    
        elif isinstance(frame, LLMFullResponseEndFrame):
            if self._buffer.strip():
                if not self.hard_pattern_no_space.search(self._buffer.strip()):
                    self._buffer = self._buffer.strip() + "."
                    
                smoothed = self.smoother_pattern.sub('', self._buffer)
                smoothed_sentence = self.bracket_pattern.sub('', smoothed).strip()
                
                logger.info(f"🧹 [TTS Queue] Final Flush: '{smoothed_sentence}'")
                await self.push_frame(TextFrame(smoothed_sentence + " "), direction)
                
            self._buffer = ""
            await self.push_frame(frame, direction)
            
        elif isinstance(frame, LLMFullResponseStartFrame):
            self._buffer = ""
            await self.push_frame(frame, direction)
            
        elif isinstance(frame, (CancelFrame, InterruptionFrame)):
            self._buffer = ""
            await self.push_frame(frame, direction)
            
        else:
            await self.push_frame(frame, direction)