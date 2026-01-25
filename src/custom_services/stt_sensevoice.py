import os
import re
import asyncio
import numpy as np
from funasr import AutoModel
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    TextFrame, 
    TranscriptionFrame, # <--- NEW IMPORT
    ErrorFrame, 
    AudioRawFrame, 
    StartFrame, 
    Frame,
    UserStartedSpeakingFrame, 
    UserStoppedSpeakingFrame
)

class SenseVoiceSTTService(FrameProcessor):
    def __init__(self, model_id: str, device: str = "cpu", **kwargs):
        super().__init__(**kwargs)
        
        hf_home = os.getenv("HF_HOME")
        if not hf_home: raise ValueError("HF_HOME is not set")
        
        repo_name = model_id.split("/")[-1]
        model_dir = os.path.join(hf_home, repo_name)
        
        if not os.path.exists(model_dir):
            raise FileNotFoundError(f"Model not found at {model_dir}")

        print(f"✅ SenseVoice Loading from: {model_dir}")

        self.model = AutoModel(
            model=model_dir,
            device=device,
            disable_update=True,
            log_level="ERROR"
        )
        
        self.audio_buffer = bytearray()
        self.is_speaking = False
        self.silence_frames = 0
        self.SPEECH_THRESHOLD = 2000.0 
        self.SILENCE_LIMIT = 30
        self.can_speak = False 

    async def _unlock_after_delay(self):
        await asyncio.sleep(2.0)
        print("🔓 STT: Audio Unlocked! You can speak now.")
        self.can_speak = True

    async def process_frame(self, frame: Frame, direction):
        # 1. StartFrame
        if isinstance(frame, StartFrame):
            print("🚀 STT: StartFrame received. Initializing...")
            await super().process_frame(frame, direction)
            await self.push_frame(frame, direction)
            asyncio.create_task(self._unlock_after_delay())
            return

        # 2. Audio
        if isinstance(frame, AudioRawFrame):
            if not self.can_speak:
                return 

            data_s16 = np.frombuffer(frame.audio, dtype=np.int16)
            rms = np.sqrt(np.mean(data_s16.astype(np.float32)**2))
            
            if rms > self.SPEECH_THRESHOLD:
                if not self.is_speaking:
                    print("🟢 Energy VAD: Start Speaking")
                    self.is_speaking = True
                    await self.push_frame(UserStartedSpeakingFrame(), direction)
                
                self.silence_frames = 0
                self.audio_buffer.extend(frame.audio)
            
            elif self.is_speaking:
                self.silence_frames += 1
                self.audio_buffer.extend(frame.audio) 
                
                if self.silence_frames > self.SILENCE_LIMIT:
                    print(f"🔴 Energy VAD: Stop ({len(self.audio_buffer)} bytes)")
                    self.is_speaking = False
                    
                    # Transcribe and push BEFORE Stop signal
                    await self._transcribe_and_push(direction)
                    await asyncio.sleep(0.02) 
                    
                    await self.push_frame(UserStoppedSpeakingFrame(), direction)
                    self.audio_buffer = bytearray()
            
        else:
            await super().process_frame(frame, direction)

    async def _transcribe_and_push(self, direction):
        try:
            if len(self.audio_buffer) < 16000:
                print("⚠️ Speech too short.")
                return

            print("⚡ Transcribing...")
            data_s16 = np.frombuffer(self.audio_buffer, dtype=np.int16)
            float32_data = data_s16.astype(np.float32) / 32768.0

            res = self.model.generate(
                input=float32_data, cache={}, language="en", use_itn=True
            )
            
            raw_text = res[0]['text'] if isinstance(res, list) else str(res)
            clean_text = re.sub(r'<\|.*?\|>', '', raw_text).strip()
            
            if clean_text and re.search(r'[a-zA-Z0-9]', clean_text):
                print(f"🎤 STT Final: {clean_text}")
                
                # --- FIX: Use TranscriptionFrame (Not TextFrame) ---
                # This tells the Aggregator "This is user input"
                # And tells TTS "Ignore this, it's not for you"
                await self.push_frame(TranscriptionFrame(clean_text, "", ""), direction)
                
            else:
                print(f"🗑️ Garbage/Silence")

        except Exception as e:
            print(f"STT Error: {e}")
            await self.push_frame(ErrorFrame(f"STT Error: {e}"), direction)
