import os
import re
import time
import base64
import aiohttp
import io
import numpy as np
from scipy.io import wavfile
from typing import AsyncGenerator
from loguru import logger
from pipecat.services.ai_services import TTSService
from pipecat.frames.frames import Frame, TTSAudioRawFrame

class F5TTSService(TTSService):
    """Pipecat client for the Optimized F5-TTS FastAPI Server"""
    
    def __init__(self, api_url: str, speaking_state: dict, sample_rate: int = 24000):
        super().__init__(sample_rate=sample_rate)
        
        # ⚡ FIX: Initialize required Pipecat 0.0.104 settings
        self._settings.model = "F5TTS_Base"
        self._settings.voice = os.getenv("F5_VOICE_ID", "default")
        self._settings.language = "en"
        
        self.api_url = api_url.rstrip("/")
        self.speaking_state = speaking_state
        self.voice_id = os.getenv("F5_VOICE_ID", "default")

    def can_generate_metrics(self) -> bool:
        return True

    # ⚡ FIX: Type hint as AsyncGenerator and use 'yield'
    async def run_tts(self, text: str, *args, **kwargs) -> AsyncGenerator[Frame, None]:
        # ⚡ FIX: Skip punctuation-only text (e.g. ".") that produces noise and
        # triggers VAD truncation, killing all subsequent audio for the response.
        if not text or not text.strip() or not re.search(r'[a-zA-Z0-9\u4e00-\u9fff]', text):
            logger.debug(f"⏭️ [F5-TTS] Skipping trivial text: '{text}'")
            return

        # ⚡ FIX: Flip the switch to True so the loop doesn't instantly cancel itself!
        self.speaking_state["is_speaking"] = True
        
        url = f"{self.api_url}/v1/audio/speech/stream"
        
        # ⚡ FIX: Strip experimental parameters to rely on the server's stable defaults
        payload = {
            "text": text,
            "speaker_id": self.voice_id,
            "ref_text": "Life is all around us and it carries on in unique and diverse ways."
        }
        
        try:
            async with aiohttp.ClientSession() as session:
                start_time = time.time()
                first_byte_received = False
                
                async with session.post(url, json=payload) as response:
                    if response.status != 200:
                        err = await response.text()
                        logger.error(f"❌ [F5-TTS] API Error {response.status}: {err}")
                        return

                    # ⚡ FIX: Stream chunks in REAL-TIME inside the loop. 
                    sr = 24000
                    frame_size = int(sr * 0.02) * 2 # 20ms of 16-bit audio
                    audio_buffer = bytearray() # ⚡ FIX: Initialize accumulator
                    
                    async for line in response.content:
                        if not self.speaking_state.get("is_speaking", True):
                            break

                        line_str = line.decode('utf-8').strip()
                        if not line_str or not line_str.startswith("data: "):
                            continue
                            
                        b64_data = line_str[6:]
                        if b64_data == "[DONE]": break
                        if b64_data.startswith("[ERROR]"):
                            logger.error(f"❌ [F5-TTS] Stream Error: {b64_data}")
                            break

                        chunk_bytes = base64.b64decode(b64_data)
                        
                        if not first_byte_received:
                            logger.info(f"⚡ [F5-TTS] TTFB: {(time.time() - start_time) * 1000:.2f}ms")
                            first_byte_received = True

                        # ⚡ FIX: Accumulate bytes to guarantee strict 20ms frames.
                        if chunk_bytes:
                            audio_buffer.extend(chunk_bytes)
                            while len(audio_buffer) >= frame_size:
                                if not self.speaking_state.get("is_speaking", True):
                                    break
                                frame_bytes = bytes(audio_buffer[:frame_size])
                                del audio_buffer[:frame_size]
                                yield TTSAudioRawFrame(
                                    audio=frame_bytes,
                                    sample_rate=sr,
                                    num_channels=1
                                )
                                
                    # ⚡ FIX: Pad and flush remainder to a strict 20ms boundary
                    if len(audio_buffer) > 0 and self.speaking_state.get("is_speaking", True):
                        padding = bytes(frame_size - len(audio_buffer))
                        yield TTSAudioRawFrame(
                            audio=bytes(audio_buffer) + padding,
                            sample_rate=sr,
                            num_channels=1
                        )
                        
        except Exception as e:
            logger.error(f"❌ [F5-TTS] Connection failure: {e}")
        finally:
            # ⚡ FIX: Reset the switch to False so future turns work correctly
            self.speaking_state["is_speaking"] = False