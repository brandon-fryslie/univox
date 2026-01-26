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
    TranscriptionFrame, ErrorFrame, AudioRawFrame, StartFrame, Frame,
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
        self.SILENCE_LIMIT = 20
        
        if os.path.exists("speaking.lock"):
            os.remove("speaking.lock")
        
        self.ptt_enabled = os.getenv("PUSH_TO_TALK", "false").lower() == "true"
        self.is_recording = not self.ptt_enabled 
        self.stop_event = threading.Event()
        self.flush_requested = False

    def _keyboard_listener(self):
        """Listens for SPACE key."""
        # Note: terminal settings are now protected by main.py
        fd = sys.stdin.fileno()
        if not os.isatty(fd):
            return

        # We set cbreak ONLY for this thread's context if possible, 
        # but tty.setcbreak applies to the file descriptor globally.
        # This is why we need main.py to handle the restoration.
        try:
            tty.setcbreak(fd)
            
            while not self.stop_event.is_set():
                if select.select([sys.stdin], [], [], 0.1)[0]:
                    key = sys.stdin.read(1)
                    
                    if key == ' ': 
                        self.is_recording = not self.is_recording
                        if self.is_recording:
                            print("\n   [🔴 MIC ACTIVE]")
                        else:
                            print("\n   [🔇 MIC MUTED - FLUSHING]")
                            self.flush_requested = True
                    
                    # Detect Ctrl+C manually as a character
                    elif key == '\x03': 
                        # We just break the loop. 
                        # main.py's signal handler will catch the actual OS signal
                        # or we can raise KeyboardInterrupt to trigger it.
                        os.kill(os.getpid(), 2) # Send SIGINT to self
                        break
                        
        except Exception as e:
            print(f"Keyboard Error: {e}")

    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            print("🚀 STT: Initialized.")
            if self.ptt_enabled:
                self.kb_thread = threading.Thread(target=self._keyboard_listener, daemon=True)
                self.kb_thread.start()
            await super().process_frame(frame, direction)
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, AudioRawFrame):
            if os.path.exists("speaking.lock"):
                return 

            if self.flush_requested:
                self.flush_requested = False
                if len(self.audio_buffer) > 0:
                    print(f"⏩ Manual Flush ({len(self.audio_buffer)} bytes)")
                    await self._transcribe_and_push(direction)
                    self.audio_buffer = bytearray()
                    self.is_speaking = False
                return

            if not self.is_recording:
                return 

            data_s16 = np.frombuffer(frame.audio, dtype=np.int16)
            rms = np.sqrt(np.mean(data_s16.astype(np.float32)**2))
            
            if rms > self.SPEECH_THRESHOLD:
                if not self.is_speaking:
                    print("🟢 Energy VAD: Start")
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
            if len(self.audio_buffer) < 4000:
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
