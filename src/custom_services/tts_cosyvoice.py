import os
import uuid
import numpy as np
import scipy.signal 
from cosyvoice.cli.cosyvoice import CosyVoice
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    Frame, TextFrame, AudioRawFrame, TTSStartedFrame, TTSStoppedFrame, StartFrame,
    LLMFullResponseEndFrame
)

class CosyVoiceTTSService(FrameProcessor):
    def __init__(self, model_id: str, device: str = "cpu", **kwargs):
        super().__init__(**kwargs)
        
        hf_home = os.getenv("HF_HOME")
        repo_name = model_id.split("/")[-1]
        model_dir = os.path.join(hf_home, repo_name)
        print(f"✅ CosyVoice Loading from: {model_dir}")

        self.model = CosyVoice(model_dir)
        self.text_buffer = "" 
        
        # Audio Settings
        self.MODEL_RATE = 22050
        self.OUTPUT_RATE = 48000 
        
        self.spk_id = "中文女" 
        try:
            if hasattr(self.model, 'frontend') and hasattr(self.model.frontend, 'spk2id'):
                available = list(self.model.frontend.spk2id.keys())
                self.spk_id = available[0]
                for spk in available:
                    if "En" in spk or "en" in spk:
                        self.spk_id = spk
                        break
            print(f"✅ Selected Speaker ID: '{self.spk_id}'")
        except:
            pass

    async def _generate_audio(self, text: str, direction):
        print(f"🔊 TTS Generating: '{text}'")
        await self.push_frame(TTSStartedFrame(), direction)

        try:
            output_generator = self.model.inference_sft(text, self.spk_id)

            for i, result in enumerate(output_generator):
                if 'tts_speech' in result:
                    audio_tensor = result['tts_speech']
                    audio_data_22k = audio_tensor.numpy().flatten()
                    
                    # 1. Resample 22k -> 48k
                    num_samples = int(len(audio_data_22k) * self.OUTPUT_RATE / self.MODEL_RATE)
                    audio_data_48k = scipy.signal.resample(audio_data_22k, num_samples)
                    
                    # 2. Convert to Int16
                    audio_int16 = (audio_data_48k * 32767).astype(np.int16)
                    
                    # 3. STEREO CONVERSION (Mono -> Stereo)
                    # We stack the array [L, R, L, R...]
                    stereo_audio = np.column_stack((audio_int16, audio_int16)).flatten()
                    
                    audio_frame = AudioRawFrame(
                        audio=stereo_audio.tobytes(), 
                        sample_rate=self.OUTPUT_RATE, 
                        num_channels=2 # <--- Telling transport "This is Stereo"
                    )
                    
                    if not hasattr(audio_frame, "id"):
                        audio_frame.id = str(uuid.uuid4())
                    
                    await self.push_frame(audio_frame, direction)

        except Exception as e:
            print(f"TTS Error: {e}")
        
        await self.push_frame(TTSStoppedFrame(), direction)

    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            print("🔊 TTS: Service Started! Initializing...")
            await super().process_frame(frame, direction)
            return

        if isinstance(frame, TextFrame):
            text = frame.text.strip()
            if not text: return
            
            # Fix: Add space to prevent "Thetallestmountain"
            self.text_buffer += text + " " 
            
            if any(p in text for p in [".", "?", "!", "\n"]) or len(self.text_buffer) > 100:
                clean = self.text_buffer.strip()
                if clean: await self._generate_audio(clean, direction)
                self.text_buffer = ""
            return
        
        if isinstance(frame, LLMFullResponseEndFrame):
            if self.text_buffer.strip():
                await self._generate_audio(self.text_buffer.strip(), direction)
                self.text_buffer = ""
            await super().process_frame(frame, direction)
            return

        await super().process_frame(frame, direction)
