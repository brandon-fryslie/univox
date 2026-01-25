import os
import uuid  # <--- NEW IMPORT
import torch
import numpy as np
from cosyvoice.cli.cosyvoice import CosyVoice
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    Frame, 
    TextFrame, 
    AudioRawFrame, 
    TTSStartedFrame, 
    TTSStoppedFrame, 
    StartFrame
)

class CosyVoiceTTSService(FrameProcessor):
    def __init__(self, model_id: str, device: str = "cpu", **kwargs):
        super().__init__(**kwargs)
        
        hf_home = os.getenv("HF_HOME")
        if not hf_home: raise ValueError("HF_HOME is not set")
        
        repo_name = model_id.split("/")[-1]
        model_dir = os.path.join(hf_home, repo_name)
        
        if not os.path.exists(model_dir):
            raise FileNotFoundError(f"Model not found at {model_dir}")

        print(f"✅ CosyVoice Loading from: {model_dir}")

        self.model = CosyVoice(model_dir)
        
        # Auto-Detect Speaker
        self.spk_id = "中文女" 
        try:
            if hasattr(self.model, 'frontend') and hasattr(self.model.frontend, 'spk2id'):
                available_spks = list(self.model.frontend.spk2id.keys())
                self.spk_id = available_spks[0]
                for spk in available_spks:
                    if "En" in spk or "en" in spk:
                        self.spk_id = spk
                        break
            print(f"✅ Selected Speaker ID: '{self.spk_id}'")
        except Exception as e:
            print(f"⚠️ Could not detect speakers: {e}. Using fallback '{self.spk_id}'")

    async def process_frame(self, frame: Frame, direction):
        # 1. Handle StartFrame
        if isinstance(frame, StartFrame):
            print("🔊 TTS: Service Started! Initializing...")
            await super().process_frame(frame, direction)
            return

        # 2. Handle TextFrame
        if isinstance(frame, TextFrame):
            text = frame.text.strip()
            if not text:
                return

            print(f"🔊 TTS Generating: {text}")
            await self.push_frame(TTSStartedFrame(), direction)

            try:
                # Inference
                output_generator = self.model.inference_sft(
                    text, 
                    self.spk_id 
                )

                for i, result in enumerate(output_generator):
                    if 'tts_speech' in result:
                        audio_tensor = result['tts_speech']
                        audio_data = audio_tensor.numpy().flatten()
                        
                        # Float32 -> Int16
                        audio_int16 = (audio_data * 32767).astype(np.int16)
                        
                        # Create Frame
                        audio_frame = AudioRawFrame(
                            audio=audio_int16.tobytes(), 
                            sample_rate=22050, 
                            num_channels=1
                        )
                        
                        # --- FIX: Manually Assign ID ---
                        # Pipecat 0.0.100 observers crash without this
                        if not hasattr(audio_frame, "id"):
                            audio_frame.id = str(uuid.uuid4())
                        # -------------------------------
                        
                        await self.push_frame(audio_frame, direction)

            except Exception as e:
                print(f"TTS Error: {e}")
            
            await self.push_frame(TTSStoppedFrame(), direction)
        
        # 3. Pass everything else
        else:
            await super().process_frame(frame, direction)
