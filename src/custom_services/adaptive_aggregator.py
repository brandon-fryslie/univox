"""
Adaptive Sentence Aggregator Module

This module replaces monolithic regex splitting with an intelligent, 
context-aware State Machine for Sentence Boundary Detection (SBD).

It dynamically toggles between:
1. Fast List Mode (Low Latency): Splits aggressively on commas for short items (e.g., counting).
2. Conversational Mode (High Prosody): Waits for terminal punctuation to give TTS full context.
3. Pressure Valve Mode (Anti-Stall): Safely splits long run-on sentences to prevent buffering stalls.

At the "Exit Gate" before synthesis, it applies a Deterministic Prosody Smoother 
to strip soft punctuation, eliminating unnatural staccato breaths in the TTS audio.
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
    def __init__(self, list_threshold: int = 25, pressure_valve: int = 150, flush_timeout: float = 3.0):
        """
        Initialize the Adaptive SBD Aggregator.
        
        Args:
            list_threshold (int): If a clause is shorter than this, treat as a list/count and split instantly.
            pressure_valve (int): If the buffer exceeds this length, force a split on the next soft boundary.
            flush_timeout (float): Max seconds to wait for a boundary before forcing a flush.
        """
        super().__init__()
        self._buffer = ""
        self.list_threshold = list_threshold
        self.pressure_valve = pressure_valve
        self.flush_timeout = flush_timeout
        self._buffer_start_time = 0.0
        
        logger.info(f"🧠 [Adaptive SBD] Initialized | List: {list_threshold}c | Valve: {pressure_valve}c | Timeout: {flush_timeout}s")
        
        # ---------------------------------------------------------------------
        # Regex Boundary Definitions
        # ---------------------------------------------------------------------
        # 1. Abbreviation Shield (Lookbehinds): Prevents splitting on "Mr. ", "Dr. ", etc.
        titles = r"(?<!\bMr)(?<!\bDr)(?<!\bMs)(?<!\bMrs)(?<!\bSt)(?<!\bMt)(?<!\bProf)"
        
        # 2. Hard Boundaries (Terminal): Periods, question marks, exclamation points.
        # Strict Lookahead (?=\s) ensures we don't chop decimals or acronyms at the end of the buffer.
        # (Chinese punctuation [。！？] natively acts as a boundary without needing spaces).
        self.hard_pattern = re.compile(f'{titles}(?:[.!?]+(?=\\s)|[。！？]+)')
        
        # 3. Soft Boundaries (Pauses): Commas and Semicolons.
        # Number Protection: (?<!\d) and (?!\d) guarantee "20,000" is never split.
        self.soft_pattern = re.compile(r'(?:(?<!\d)[,:;]+(?!\d)(?=\s)|[，；：]+)')
        
        # 4. Prosody Smoother: Used at the exit gate to strip soft punctuation.
        self.smoother_pattern = re.compile(r'(?:(?<!\d)[,:;]+(?!\d)|[，；：]+)')

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        # CRITICAL: Allow Pipecat lifecycle frames to pass through
        await super().process_frame(frame, direction)

        if isinstance(frame, TextFrame):
            if not self._buffer:
                self._buffer_start_time = time.time()
            
            self._buffer += frame.text
            
            while True:
                # Find all potential grammatical boundaries in the current buffer
                hard_matches = list(self.hard_pattern.finditer(self._buffer))
                soft_matches = list(self.soft_pattern.finditer(self._buffer))
                
                # Order them left-to-right as they appear in the text
                all_matches = sorted(hard_matches + soft_matches, key=lambda x: x.start())
                split_index = -1
                
                for match in all_matches:
                    is_hard = match in hard_matches
                    clause_length = match.start()
                    
                    if is_hard:
                        # TERMINAL PUNCTUATION: Always split to complete the thought
                        split_index = match.end()
                        break
                    else:
                        # ⚡ ADAPTIVE SBD POLICY ⚡
                        # 1. Fast List Detection: Short clauses ("One,") are split instantly for low latency
                        if clause_length <= self.list_threshold:
                            logger.debug(f"⚡ [Adaptive SBD] Fast List triggered ({clause_length}c <= {self.list_threshold}c)")
                            split_index = match.end()
                            break
                        # 2. Pressure Valve: Run-on sentences are safely broken to prevent pipeline stalls
                        elif len(self._buffer) >= self.pressure_valve:
                            logger.debug(f"🗜️ [Adaptive SBD] Pressure Valve triggered ({len(self._buffer)}c >= {self.pressure_valve}c)")
                            split_index = match.end()
                            break
                        # 3. Conversational Prosody: Normal mid-sentence commas are IGNORED to preserve TTS intonation
                
                # ⚡ TIME-BASED FALLBACK (Anti-Stall)
                # If the LLM hangs or stops generating punctuation entirely
                if split_index == -1 and self._buffer:
                    if (time.time() - self._buffer_start_time) > self.flush_timeout:
                        if soft_matches:
                            logger.warning(f"⏱️ [Adaptive SBD] Timeout ({self.flush_timeout}s). Falling back to last soft boundary.")
                            split_index = soft_matches[-1].end()
                        # NOTE: We intentionally DO NOT arbitrarily split `len(self._buffer)` here, 
                        # because that would slice the last word directly in half. We wait.
                
                # -------------------------------------------------------------
                # THE EXIT GATE: Yield to TTS
                # -------------------------------------------------------------
                if split_index > 0:
                    sentence = self._buffer[:split_index]
                    self._buffer = self._buffer[split_index:]
                    self._buffer_start_time = time.time()  # Reset timer for remaining buffer
                    
                    if sentence.strip():
                        # ⚡ DETERMINISTIC PROSODY SMOOTHER
                        # Strip soft punctuation (e.g., commas) so TTS doesn't render robotic breath intakes.
                        # The lookarounds guarantee that "20,000" remains perfectly intact.
                        smoothed_sentence = self.smoother_pattern.sub('', sentence)
                        
                        logger.info(f"🗣️ [TTS Queue] Yielding: '{smoothed_sentence.strip()}' (Original: '{sentence.strip()}')")
                        await self.push_frame(TextFrame(smoothed_sentence), direction)
                else:
                    # Buffer is not ready to be split, wait for more tokens
                    break
                    
        # ---------------------------------------------------------------------
        # Control Frame Handling
        # ---------------------------------------------------------------------
        elif isinstance(frame, LLMFullResponseEndFrame):
            # The LLM is done. Flush whatever text remains in the buffer immediately.
            if self._buffer.strip():
                smoothed_sentence = self.smoother_pattern.sub('', self._buffer)
                logger.info(f"🧹 [TTS Queue] Final Flush: '{smoothed_sentence.strip()}'")
                await self.push_frame(TextFrame(smoothed_sentence), direction)
            
            self._buffer = ""
            await self.push_frame(frame, direction)
            
        elif isinstance(frame, LLMFullResponseStartFrame):
            self._buffer = ""
            await self.push_frame(frame, direction)
            
        elif isinstance(frame, (CancelFrame, InterruptionFrame)):
            logger.debug("🛑 [Adaptive SBD] Interruption received. Clearing buffer.")
            self._buffer = ""
            await self.push_frame(frame, direction)
            
        else:
            # Pass through all non-text frames (e.g., Audio, VAD signals) untouched
            await self.push_frame(frame, direction)
