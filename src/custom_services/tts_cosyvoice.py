import os
import uuid
import asyncio
import numpy as np
import scipy.io.wavfile as wav
import subprocess
from cosyvoice.cli.cosyvoice import CosyVoice
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    Frame, TextFrame, StartFrame, LLMFullResponseEndFrame, TTSStartedFrame, TTSStoppedFrame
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
        self.spk_id = "中文女" 
        
        # Try to detect English speaker
        try:
            if hasattr(self.model, 'frontend') and hasattr(self.model.frontend, 'spk2id'):
                available = list(self.model.frontend.spk2id.keys())
                for spk in available:
                    if "En" in spk or "en" in spk:
                        self.spk_id = spk
                        break
        except: pass

# ... inside _play_via_system method ...

    def _play_via_system(self, audio_data, rate):
        """Saves to disk and plays via 'aplay' (ALSA)"""
        filename = f"tts_output_{uuid.uuid4().hex[:6]}.wav"
        
        try:
            # 1. Save WAV
            wav.write(filename, rate, audio_data)
            
            # 2. Create Lock
            with open("speaking.lock", "w") as f: f.write("1")

            print(f"🔊 Playing {filename} via aplay...")
            
            # 3. Play using APLAY (ALSA Standard Player)
            # -D plughw:0,0 is sometimes needed, but default usually works for WAV
            subprocess.run(["aplay", filename], check=True)
            
        except Exception as e:
            print(f"❌ System Playback Error: {e}")
            # Fallback: Try playing via 'sox' if installed (optional)
            # subprocess.run(["play", filename]) 
            
        finally:
            # 4. Remove Lock
            if os.path.exists("speaking.lock"):
                os.remove("speaking.lock")
            
            # 5. Cleanup
            if os.path.exists(filename):
                os.remove(filename)

    async def _generate_audio(self, text: str, direction):
        print(f"🔊 TTS Generating: '{text}'")
        await self.push_frame(TTSStartedFrame(), direction)
        
        try:
            # Run inference in a separate thread so we don't block the main loop
            output_generator = await asyncio.to_thread(self.model.inference_sft, text, self.spk_id)

            for i, result in enumerate(output_generator):
                if 'tts_speech' in result:
                    audio_tensor = result['tts_speech']
                    audio_data = audio_tensor.numpy().flatten()
                    
                    # Convert Float32 to Int16
                    audio_int16 = (audio_data * 32767).astype(np.int16)
                    
                    # Play via System Command (Blocking call in thread)
                    # We send 22050Hz because that is what CosyVoice outputs. 
                    # 'paplay' handles the resampling to 48kHz for your hardware automatically.
                    await asyncio.to_thread(self._play_via_system, audio_int16, 22050)

        except Exception as e:
            print(f"TTS Error: {e}")
            
        await self.push_frame(TTSStoppedFrame(), direction)

    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            await super().process_frame(frame, direction)
            return

        if isinstance(frame, TextFrame):
            text = frame.text.strip()
            if not text: return
            
            # Simple buffering to ensure full sentences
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
