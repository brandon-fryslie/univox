import os
import time
import wave
import numpy as np
from datetime import datetime
from loguru import logger

from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import (
    Frame,
    StartFrame,
    TTSAudioRawFrame,
    LLMFullResponseStartFrame,
    LLMFullResponseEndFrame
)

class AudioDiagnosticsProcessor(FrameProcessor):
    """
    Real-time acoustic evaluator.
    Generates a post-turn Markdown report diagnosing distortion.
    """
    def __init__(self, output_dir: str = "diagnostics"):
        super().__init__()
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)
        self._reset_turn_stats()

    def _reset_turn_stats(self):
        self.in_turn = False
        self.total_frames = 0
        self.clipped_frames = 0
        self.audio_buffer = bytearray()
        self.current_sample_rate = 48000 # Default fallback

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        # REQUIRED: Pass base lifecycle frames to parent
        await super().process_frame(frame, direction)
        
        # 1. Turn Start
        if isinstance(frame, LLMFullResponseStartFrame):
            self._reset_turn_stats()
            self.in_turn = True
            await self.push_frame(frame, direction) # ⚡ FIX: Push frame downstream
            return

        # 2. Audio Processing: Mathematical Evaluation
        if isinstance(frame, TTSAudioRawFrame) and direction == FrameDirection.DOWNSTREAM:
            if not self.in_turn:
                self.in_turn = True

            self.total_frames += 1
            self.audio_buffer.extend(frame.audio)
            
            # ⚡ FIX: Lock sample rate to 48kHz (ignores the 22kHz tail pad)
            if frame.sample_rate == 48000:
                self.current_sample_rate = 48000

            # --- ACOUSTIC CHECK (Digital Clipping / Distortion) ---
            audio_data = np.frombuffer(frame.audio, dtype=np.int16)
            if len(audio_data) > 0:
                clip_ratio = np.sum(np.abs(audio_data) >= 32700) / len(audio_data)
                if clip_ratio > 0.02:
                    self.clipped_frames += 1

            await self.push_frame(frame, direction) # ⚡ FIX: Push audio downstream!
            return

        # 3. Turn End: Compile and Save Report
        if isinstance(frame, LLMFullResponseEndFrame):
            if self.in_turn and self.total_frames > 0:
                self._generate_report()
            self._reset_turn_stats()
            await self.push_frame(frame, direction) # ⚡ FIX: Push frame downstream
            return
            
        # Catch-all for other frames
        await self.push_frame(frame, direction)

    def _generate_report(self):
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_file = os.path.join(self.output_dir, f"diagnostic_report_{timestamp}.md")
        wav_file = os.path.join(self.output_dir, f"audio_dump_{timestamp}.wav")

        try:
            with wave.open(wav_file, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self.current_sample_rate) 
                wf.writeframes(self.audio_buffer)
        except Exception as e:
            logger.error(f"Failed to write diagnostic wav: {e}")

        clip_pct = (self.clipped_frames / self.total_frames) * 100 if self.total_frames > 0 else 0
        
        report = f"""# Voice AI Diagnostic Report
**Timestamp:** {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
**Audio Dump:** `{wav_file}` (Sample Rate: {self.current_sample_rate}Hz)

## 1. Acoustic Quality (The "Fuzz / Distortion" Check)
- **Total Audio Frames Processed:** {self.total_frames}
- **Clipped/Distorted Frames:** {self.clipped_frames} ({clip_pct:.1f}%)
- **Result:** {"❌ FAIL (Reduce TTS_AUDIO_GAIN in .env)" if self.clipped_frames > 0 else "✅ PASS (Waveform is clean)"}
"""
        with open(report_file, "w", encoding="utf-8") as f:
            f.write(report)
            
        logger.info(f"📊 [Diagnostics] Turn complete. Report saved to: {report_file}")