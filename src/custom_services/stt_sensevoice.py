import os
import sys
import threading
import asyncio
import termios
import tty
import select
import numpy as np
import websockets
import json
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    TranscriptionFrame, ErrorFrame, AudioRawFrame, StartFrame, Frame,
    UserStartedSpeakingFrame, UserStoppedSpeakingFrame
)

class SenseVoiceSTTService(FrameProcessor):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        
        self.ws_url = "ws://localhost:9000/v1/audio/transcriptions/ws"
        print(f"✅ STT Client Configured: {self.ws_url}")
        
        # Audio Buffers
        self.audio_buffer = bytearray()
        self.is_speaking = False
        self.silence_frames = 0
        self.SPEECH_THRESHOLD = 2000.0 
        self.SILENCE_LIMIT = 20
        
        # Cleanup lock
        if os.path.exists("speaking.lock"):
            os.remove("speaking.lock")
        
        # PTT State
        self.ptt_enabled = os.getenv("PUSH_TO_TALK", "false").lower() == "true"
        self.is_recording = not self.ptt_enabled 
        self.stop_event = threading.Event()
        self.flush_requested = False

    def _keyboard_listener(self):
        """Listens for SPACE key."""
        print("\n   ⌨️  PTT READY: Press SPACE to Toggle Mic (Ctrl+C to Quit).\n")
        fd = sys.stdin.fileno()
        
        # Check if we are in a real terminal
        if not os.isatty(fd): 
            print("⚠️  WARNING: Not a TTY. Keyboard input disabled.")
            return

        try:
            # Save original terminal settings
            old_settings = termios.tcgetattr(fd)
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
                    elif key == '\x03': # Ctrl+C
                        break
        except Exception as e:
            print(f"Keyboard Error: {e}")
        finally:
            # Restore terminal settings so your cursor comes back
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)

    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            print("🚀 STT Client: Initialized.")
            if self.ptt_enabled:
                self.kb_thread = threading.Thread(target=self._keyboard_listener, daemon=True)
                self.kb_thread.start()
            await super().process_frame(frame, direction)
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, AudioRawFrame):
            if os.path.exists("speaking.lock"): return 
            
            # Check flush
            if self.flush_requested:
                self.flush_requested = False
                if len(self.audio_buffer) > 0:
                    await self._send_to_docker(direction)
                    self.audio_buffer = bytearray()
                    self.is_speaking = False
                return

            if not self.is_recording: return 

            # VAD Logic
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
                    await self._send_to_docker(direction)
                    await self.push_frame(UserStoppedSpeakingFrame(), direction)
                    self.audio_buffer = bytearray()
        else:
            await super().process_frame(frame, direction)

    async def _send_to_docker(self, direction):
        if len(self.audio_buffer) < 4000: return

        try:
            print(f"📤 Sending {len(self.audio_buffer)} bytes to Docker...")
            async with websockets.connect(self.ws_url) as websocket:
                await websocket.send(self.audio_buffer)
                response = await websocket.recv()
                data = json.loads(response)
                text = data.get("text", "")
                
                if text:
                    print(f"🎤 Docker STT: {text}")
                    await self.push_frame(TranscriptionFrame(text, "", ""), direction)
                else:
                    print("🗑️ Docker returned empty text")
        except Exception as e:
            print(f"❌ Docker Connection Error: {e}")
            print("   (Is the container running? 'docker compose up')")
