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

# Custom frame for conversation reset
class ConversationResetFrame(Frame):
    """Frame to signal a conversation reset (e.g., when PTT button is pressed)."""
    pass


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
        
        # Track PTT state for reset detection
        self._was_recording = self.is_recording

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
        # Log frame for debugging
        frame_type = type(frame).__name__
        if not isinstance(frame, AudioRawFrame):  # Don't log every audio frame
            print(f"[SenseVoiceSTT] Received frame: {frame_type}")
        
        if isinstance(frame, StartFrame):
            print("[SenseVoiceSTT] StartFrame received - initializing STT")
            if self.ptt_enabled:
                self.kb_thread = threading.Thread(target=self._keyboard_listener, daemon=True)
                self.kb_thread.start()
            await super().process_frame(frame, direction)
            print("[SenseVoiceSTT] StartFrame processed, forwarding to next processor")
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, AudioRawFrame):
            if os.path.exists("speaking.lock"): return 
            
            # Check flush
            if self.flush_requested:
                self.flush_requested = False
                if len(self.audio_buffer) > 0:
                    await self._transcribe_audio_buffer(direction)
                    self.audio_buffer = bytearray()
                    self.is_speaking = False
                return

            # Detect PTT state change (when button is pressed to start new conversation)
            if self.ptt_enabled and self.is_recording != self._was_recording:
                if self.is_recording:
                    # PTT was just pressed to start recording - signal conversation reset
                    print("🔄 PTT Pressed: Resetting conversation context")
                    await self.push_frame(ConversationResetFrame(), direction)
                self._was_recording = self.is_recording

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
                    await self._transcribe_audio_buffer(direction)
                    await self.push_frame(UserStoppedSpeakingFrame(), direction)
                    self.audio_buffer = bytearray()
        else:
            await super().process_frame(frame, direction)

    async def _transcribe_audio_buffer(self, direction):
        """
        Send buffered audio to SenseVoice STT service for transcription.
        
        Args:
            direction: Frame processing direction for pushing transcription results
        """
        MIN_AUDIO_BYTES = 4000  # ~125ms of audio at 16kHz/16bit/mono
        
        if len(self.audio_buffer) < MIN_AUDIO_BYTES:
            print(f"⏭️  Audio buffer too small ({len(self.audio_buffer)} bytes), skipping transcription")
            return

        audio_duration_ms = len(self.audio_buffer) / 32  # 16kHz * 2 bytes = 32 bytes/ms
        
        try:
            print(f"📤 Sending {len(self.audio_buffer)} bytes ({audio_duration_ms:.0f}ms) to SenseVoice STT at {self.ws_url}...")
            
            async with websockets.connect(self.ws_url) as websocket:
                await websocket.send(self.audio_buffer)
                response = await websocket.recv()
                data = json.loads(response)
                text = data.get("text", "").strip()
                confidence = data.get("confidence", 0.0)
                
                if text:
                    print(f"🎤 SenseVoice STT Result: '{text}' (confidence: {confidence:.2f})")
                    await self.push_frame(TranscriptionFrame(text, "", ""), direction)
                else:
                    print(f"🗑️  SenseVoice STT returned empty text (buffer: {len(self.audio_buffer)} bytes)")
                    
        except websockets.exceptions.ConnectionRefusedError:
            print(f"❌ SenseVoice STT Connection Refused: Cannot connect to {self.ws_url}")
            print("   Troubleshooting:")
            print("   1. Is the STT container running? → docker compose up stt-sensevoice")
            print("   2. Check container logs → docker logs univox-sensevoice")
            print("   3. Verify port mapping → docker compose ps")
        except websockets.exceptions.InvalidStatusCode as e:
            print(f"❌ SenseVoice STT HTTP Error: {e}")
            print("   The server rejected the WebSocket upgrade request")
        except json.JSONDecodeError as e:
            print(f"❌ SenseVoice STT Invalid Response: {e}")
            print(f"   Raw response: {response[:200] if 'response' in locals() else 'N/A'}")
        except Exception as e:
            print(f"❌ SenseVoice STT Error: {type(e).__name__}: {e}")
            print("   Check docker compose logs for more details")
