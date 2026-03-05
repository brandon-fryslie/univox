"""
Adaptive Sentence Aggregator Module (Ellipsis Soft-Split Architecture)
"""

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
    def __init__(self, pressure_valve: int = 100):
        super().__init__()
        self._buffer = ""
        self._buffer_start_time = 0.0
        self._last_token_time = 0.0
        self.pressure_valve = pressure_valve
        
        logger.info(f"🧠 [Adaptive SBD] Initialized | Ellipsis Soft-Split (Valve: {pressure_valve}c)")
        
        # 1. Abbreviation Shield: Prevents splitting on "Mr. ", "Dr. ", etc.
        titles = r"(?<!\bMr)(?<!\bDr)(?<!\bMs)(?<!\bMrs)(?<!\bSt)(?<!\bMt)(?<!\bProf)"
        
        # 2. Hard Boundaries (Terminal): Requires a space to prevent splitting on decimals
        self.hard_pattern = re.compile(f'{titles}(?:[.!?]+(?=\\s)|[。！？]+)')

        # 3. Terminal Boundaries (No Space): Prevents splitting on decimals
        self.hard_pattern_no_space = re.compile(f'{titles}(?:[.!?]+|[。！？]+)$')
        
        # 4. Soft Boundaries (Pauses): Commas and Semicolons
        self.soft_pattern = re.compile(r'(?:(?<!\d)[,:;]+(?!\d)(?=\s)|[，；：]+)')
        
        # 5. Prosody Smoother: Strips soft punctuation to prevent robotic breaths
        self.smoother_pattern = re.compile(r'(?:(?<!\d)[,:;]+(?!\d)|[，；：]+)')

        # 6. Parentheses Purge: Safely removes text inside brackets e.g. " (6,190 meters)"
        self.bracket_pattern = re.compile(r'\s*\([^)]*\)')

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, TextFrame):
            if not self._buffer:
                self._buffer_start_time = time.time()
            
            self._buffer += frame.text
            self._last_token_time = time.time()
            
            while True:
                hard_matches = list(self.hard_pattern.finditer(self._buffer))
                soft_matches = list(self.soft_pattern.finditer(self._buffer))
                
                all_matches = sorted(hard_matches + soft_matches, key=lambda x: x.start())
                split_index = -1
                used_soft_boundary = False
                
                for match in all_matches:
                    is_hard = match in hard_matches
                    
                    if is_hard:
                        # Always split on terminal punctuation
                        split_index = match.end()
                        break
                    else:
                        # ⚡ PATH 2: The Ellipsis Soft-Split
                        # Only split on a comma if the buffer is getting too bloated for the GPU
                        if len(self._buffer) >= self.pressure_valve:
                            split_index = match.end()
                            used_soft_boundary = True
                            break
                
                # ⚡ 4.0s STALL DETECTOR & ELLIPSIS CONTINUATION
                # Local 14B models can stutter. We wait 4.0s to avoid chopping sentences in half.
                if split_index == -1 and self._buffer:
                    if (time.time() - self._last_token_time) >= 4.0:
                        logger.debug("⏱️ [Adaptive SBD] LLM paused for >= 4.0s. Forcing flush.")
                        split_index = len(self._buffer)
                        
                        # ⚡ SURGICAL FIX: Use an ellipsis (...) instead of a period for stalls!
                        # This tricks the TTS into keeping its pitch UP, completely eliminating 
                        # the choked/mumbling sound if the GPU lags mid-sentence.
                        if not self.hard_pattern_no_space.search(self._buffer.strip()):
                            self._buffer = self._buffer.strip() + "..."
                            split_index = len(self._buffer)
                
                if split_index > 0:
                    sentence = self._buffer[:split_index]
                    self._buffer = self._buffer[split_index:]
                    self._buffer_start_time = time.time()
                    
                    if sentence.strip():
                        # ⚡ Strip internal commas AND text inside parentheses for smooth prosody
                        smoothed_sentence = self.smoother_pattern.sub('', sentence)
                        smoothed_sentence = self.bracket_pattern.sub('', smoothed_sentence)
                        
                        logger.info(f"🗣️ [TTS Queue] Yielding: '{smoothed_sentence.strip()}' (Original: '{sentence.strip()}')")
                        await self.push_frame(TextFrame(smoothed_sentence), direction)
                else:
                    break
                    
        elif isinstance(frame, LLMFullResponseEndFrame):
            if self._buffer.strip():
                # Guarantee a terminal period on the final flush
                if not self.hard_pattern_no_space.search(self._buffer.strip()):
                    self._buffer = self._buffer.strip() + "."
                    
                # ⚡ Strip internal commas AND text inside parentheses for smooth prosody
                smoothed_sentence = self.smoother_pattern.sub('', self._buffer)
                smoothed_sentence = self.bracket_pattern.sub('', smoothed_sentence)
                
                logger.info(f"🧹 [TTS Queue] Final Flush: '{smoothed_sentence.strip()}'")
                await self.push_frame(TextFrame(smoothed_sentence), direction)
                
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