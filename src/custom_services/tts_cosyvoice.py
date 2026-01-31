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

# Load TTS timeout from environment (default: 30s, F5: 300s)
TTS_TIMEOUT = int(os.getenv("TTS_TIMEOUT", "30"))

class CosyVoiceTTSService(FrameProcessor):
    def __init__(self, api_url="http://localhost:9001/v1/audio/speech", **kwargs):
        super().__init__(**kwargs)
        
        self.api_url = api_url
        print(f"✅ TTS Client Configured: {self.api_url}")
        
        # Detect if we are using the slow F5 engine (Port 9002)
        # We can just check the string, or pass an explicit flag. 
        # Checking the URL is the simplest dynamic way.
        self.is_f5 = ":9002" in self.api_url
        if self.is_f5:
            print("⚠️  F5-TTS Mode Detected: Timeout extended to 300s.")
        
        self.text_buffer = "" 
        self.session = None

    async def start(self, frame: StartFrame):
        self.session = aiohttp.ClientSession()

    async def stop(self):
        if self.session:
            await self.session.close()
        await super().stop()

    def _play_via_system(self, audio_data, rate):
        """Saves bytes to disk and plays via 'aplay'"""
        filename = f"tts_{uuid.uuid4().hex[:6]}.wav"
        
        try:
            with open("speaking.lock", "w") as f: f.write("1")
            wav.write(filename, rate, audio_data)
            subprocess.run(["aplay", "-q", filename], check=True)
            
        except Exception as e:
            print(f"❌ Playback Error: {e}")
            
        finally:
            if os.path.exists("speaking.lock"):
                os.remove("speaking.lock")
            if os.path.exists(filename):
                os.remove(filename)

    async def _generate_audio(self, text: str, direction):
        if not self.session:
            self.session = aiohttp.ClientSession()

        print(f"🔊 Sending to {self.api_url}: '{text}'")
        await self.push_frame(TTSStartedFrame(), direction)
        
        # --- DYNAMIC TIMEOUT LOGIC ---
        # F5 (CPU) needs 5 minutes. Others use TTS_TIMEOUT from env (default 30s).
        timeout_seconds = 300 if self.is_f5 else TTS_TIMEOUT
        timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        
        try: 
            
            async with self.session.post(
                self.api_url, 
                json={"text": text, "speaker_id": "univox"},
                timeout=timeout 
            ) as response:
                
                if response.status != 200:
                    print(f"❌ TTS Server Error: {response.status}")
                    # Print body for debugging errors
                    try:
                        err_text = await response.text()
                        print(f"   Details: {err_text}")
                    except: pass
                    return

                audio_bytes = await response.read()
                
                if len(audio_bytes) > 0:
                    if self.is_f5:
                        print(f"✅ F5 Audio Received ({len(audio_bytes)} bytes). Playing...")

                    audio_data = np.frombuffer(audio_bytes, dtype=np.int16)
                    # 24000 is generally safe for all 3 engines
                    await asyncio.to_thread(self._play_via_system, audio_data, 24000)

        except asyncio.TimeoutError:
            print(f"❌ TTS Timeout: Server took longer than {timeout_seconds}s.")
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
