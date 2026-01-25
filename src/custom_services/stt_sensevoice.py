import os
import re
import asyncio
import threading
import sys
import termios
import tty
import select
import numpy as np
from dotenv import load_dotenv
from funasr import AutoModel
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    TextFrame, TranscriptionFrame, ErrorFrame, AudioRawFrame, StartFrame, Frame,
    UserStartedSpeakingFrame, UserStoppedSpeakingFrame
)

load_dotenv(override=True)

class SenseVoiceSTTService(FrameProcessor):
    def __init__(self, model_id: str, device: str = "cpu", **kwargs):
        super().__init__(**kwargs)
        
        hf_home = os.getenv("HF_HOME")
        repo_name = model_id.split("/")[-1]
        model_dir = os.path.join(hf_home, repo_name)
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
        
        # --- NEW: PUSH-TO-TALK LOGIC ---
        self.ptt_enabled = os.getenv("PUSH_TO_TALK", "false").lower() == "true"
        self.is_recording = not self.ptt_enabled # Default to open if PTT is off
        
        if self.ptt_enabled:
            print("\n🎤 PUSH-TO-TALK ENABLED: Press ENTER to Start/Stop speaking.\n")
            # Start keyboard listener in background thread
            self.stop_event = threading.Event()
            self.kb_thread = threading.Thread(target=self._keyboard_listener, daemon=True)
            self.kb_thread.start()
        else:
            print("🎤 Standard VAD Mode Active.")

    def _keyboard_listener(self):
        """Listens for ENTER key to toggle recording state."""
        print("   ⌨️ Keyboard Listener Active. Press ENTER to toggle Mic.")
        while not self.stop_event.is_set():
            if select.select([sys.stdin], [], [], 0.1)[0]:
                sys.stdin.read(1) # Consume the keypress
                self.is_recording = not self.is_recording
                status = "🔴 REC (Speak Now)" if self.is_recording else "🔇 MUTED"
                print(f"\n   [{status}]")

    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            print("🚀 STT: StartFrame received. Initializing...")
            await super().process_frame(frame, direction)
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, AudioRawFrame):
            # --- PTT GATEKEEPER ---
            if not self.is_recording:
                # If muted, we discard audio and do absolutely nothing
                return 
            # ----------------------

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
                await self.push_frame(TranscriptionFrame(clean_text, "", ""), direction)
            else:
                print(f"🗑️ Garbage/Silence")

        except Exception as e:
            print(f"STT Error: {e}")
            await self.push_frame(ErrorFrame(f"STT Error: {e}"), direction)
