import os
import uuid
import asyncio
import aiohttp
import numpy as np
import scipy.io.wavfile as wav
import subprocess
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    Frame, TextFrame, StartFrame, LLMFullResponseEndFrame, TTSStartedFrame, TTSStoppedFrame
)

class CosyVoiceTTSService(FrameProcessor):
    def __init__(self, model_id: str = "", device: str = "cpu", **kwargs):
        super().__init__(**kwargs)
        
        self.api_url = "http://localhost:9001/v1/audio/speech"
        print(f"✅ TTS Client Configured: {self.api_url}")
        
        self.text_buffer = "" 
        self.session = None

    async def start(self, frame: StartFrame):
        # FIX: Just initialize the session. 
        # Do NOT call super().process_frame(frame) here, 
        # because the main process_frame method handles that.
        self.session = aiohttp.ClientSession()

    async def stop(self):
        if self.session:
            await self.session.close()
        await super().stop()

    def _play_via_system(self, audio_data, rate):
        """Saves bytes to disk and plays via 'aplay'"""
        filename = f"tts_{uuid.uuid4().hex[:6]}.wav"
        
        try:
            # 1. Create Lock
            with open("speaking.lock", "w") as f: f.write("1")

            # 2. Save WAV
            wav.write(filename, rate, audio_data)
            
            # 3. Play (Blocking)
            # -q suppresses the text output from aplay
            subprocess.run(["aplay", "-q", filename], check=True)
            
        except Exception as e:
            print(f"❌ Playback Error: {e}")
            
        finally:
            # 4. Cleanup
            if os.path.exists("speaking.lock"):
                os.remove("speaking.lock")
            if os.path.exists(filename):
                os.remove(filename)

    async def _generate_audio(self, text: str, direction):
        if not self.session:
            self.session = aiohttp.ClientSession()

        print(f"🔊 Sending to Docker: '{text}'")
        await self.push_frame(TTSStartedFrame(), direction)
        
        try:
            async with self.session.post(
                self.api_url, 
                json={"text": text, "speaker_id": "auto"}
            ) as response:
                
                if response.status != 200:
                    print(f"❌ TTS Server Error: {response.status}")
                    text = await response.text()
                    print(f"   Details: {text}")
                    return

                # Collect all audio bytes 
                audio_bytes = await response.read()
                
                if len(audio_bytes) > 0:
                    # Convert raw bytes back to numpy for wav writing
                    audio_data = np.frombuffer(audio_bytes, dtype=np.int16)
                    
                    # Play via System
                    await asyncio.to_thread(self._play_via_system, audio_data, 22050)

        except Exception as e:
            print(f"❌ TTS Client Error: {e}")
            
        await self.push_frame(TTSStoppedFrame(), direction)

    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            await self.start(frame)
            await super().process_frame(frame, direction)
            return

        if isinstance(frame, TextFrame):
            text = frame.text.strip()
            if not text: return
            
            self.text_buffer += text + " "
            # Buffer full sentences (split by punctuation)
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
