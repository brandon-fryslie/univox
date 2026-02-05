import os
import io
import asyncio
import aiohttp
import websockets
import json
import re
import time
import hashlib
import numpy as np
import threading
import queue
import wave
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    Frame, TextFrame, StartFrame, LLMFullResponseEndFrame, TTSStartedFrame, TTSStoppedFrame
)
from .stt_sensevoice import ConversationResetFrame
from ..utils import log_print, INFO, DEBUG, WARNING, ERROR, SUCCESS
from ..resilience.circuit_breaker import CircuitBreaker
from ..resilience.bulkhead import Bulkhead, BulkheadFullError

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🔧 CONFIGURATION
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
TTS_TIMEOUT = int(os.getenv("TTS_TIMEOUT", "60"))
TTS_USE_WEBSOCKET = os.getenv("TTS_USE_WEBSOCKET", "true").lower() == "true"
TTS_CLIENT_DEBUG_WRITE_AUDIO = os.getenv("TTS_CLIENT_DEBUG_WRITE_AUDIO", "false").lower() == "true"

# Playback Settings
JITTER_BUFFER_TARGET_BYTES = 11025 # ~0.5s pre-roll for smoothness
SAMPLE_RATE = 22050

class TextBufferManager:
    """Manages sentence buffering to ensure coherent TTS generation."""
    def __init__(self):
        self._pending_text: str = ""
        self._sent_hashes: set = set()

    def add_text(self, text: str):
        if not text: return
        # Simple deduplication
        h = hashlib.md5(re.sub(r'\s+', ' ', text.lower()).encode()).hexdigest()
        if h not in self._sent_hashes:
            self._pending_text += text

    def flush_remaining(self) -> Optional[str]:
        if not self._pending_text: return None
        text = self._pending_text
        self._pending_text = ""
        
        # Mark sent
        h = hashlib.md5(re.sub(r'\s+', ' ', text.lower()).encode()).hexdigest()
        self._sent_hashes.add(h)
        if len(self._sent_hashes) > 50: self._sent_hashes.pop()
        return text

    def reset(self):
        self._pending_text = ""

class DirectAudioPlayer:
    """Uses sounddevice OutputStream for gapless playback."""
    def __init__(self):
        self._stream = None
        self._available = False
        
    async def initialize(self):
        try:
            import sounddevice as sd
            self._available = True
            # blocksize=0 allows variable packet sizes (crucial for network streams)
            self._stream = sd.OutputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype='int16', 
                latency='low', blocksize=0
            )
            self._stream.start()
            log_print("✅ [Audio] Gapless OutputStream initialized", SUCCESS)
        except Exception as e:
            self._available = False
            log_print(f"⚠️  [Audio] Output init failed: {e}", WARNING)
            
    async def shutdown(self):
        if self._stream:
            self._stream.stop()
            self._stream.close()

    async def play_audio(self, data: np.ndarray):
        if self._available and self._stream:
            try:
                if not data.flags['C_CONTIGUOUS']:
                    data = np.ascontiguousarray(data)
                self._stream.write(data)
            except Exception as e:
                log_print(f"⚠️  [Audio] Write error: {e}", WARNING)

class CosyVoiceTTSService(FrameProcessor):
    def __init__(self, api_url, speaking_state=None, **kwargs):
        super().__init__(**kwargs)
        self.api_url = api_url
        self._buffer = TextBufferManager()
        self._player = DirectAudioPlayer()
        
        # FIXED: Use keyword arguments to avoid TypeError
        self._cb = CircuitBreaker("tts", failure_threshold=3, recovery_timeout=30)
        self._bh = Bulkhead("tts", max_concurrent=1, max_queue=5)
        
        self._speaking = speaking_state if speaking_state else {}
        self._lock = asyncio.Lock()
        self.session = None
        log_print(f"✅ [TTS] Client configured: {api_url}", SUCCESS)

    async def start(self, frame: StartFrame):
        self.session = aiohttp.ClientSession()
        await self._player.initialize()

    async def stop(self):
        await self._player.shutdown()
        if self.session: await self.session.close()

    async def _generate(self, text: str, direction):
        log_print(f"🗣️  [TTS] Synthesizing: '{text[:60]}...'", INFO)
        
        async def _exec():
            await self.push_frame(TTSStartedFrame(), direction)
            async with self._lock: self._speaking["is_speaking"] = True
            
            if TTS_USE_WEBSOCKET:
                await self._stream_ws(text)
            else:
                await self._req_http(text)
                
            async with self._lock: self._speaking["is_speaking"] = False
            await self.push_frame(TTSStoppedFrame(), direction)

        try:
            await self._bh.execute(_exec())
        except BulkheadFullError:
            log_print("⚠️  [TTS] Dropped request (busy)", WARNING)

    async def _req_http(self, text):
        try:
            async with self.session.post(self.api_url, json={"text": text}) as r:
                if r.status != 200: return
                async for chunk in r.content.iter_chunked(4096):
                    if len(chunk) > 100:
                        data = np.frombuffer(chunk, dtype=np.int16)
                        await self._player.play_audio(data)
        except Exception as e:
            log_print(f"❌ [TTS] HTTP Error: {e}", ERROR)

    async def _stream_ws(self, text):
        url = self.api_url.replace('http', 'ws').replace('/v1/audio/speech', '/v1/audio/speech/stream')
        jitter_buffer = bytearray()
        is_buffering = True
        
        # Buffer for debug file writing
        full_session_audio = bytearray() if TTS_CLIENT_DEBUG_WRITE_AUDIO else None
        
        start_t = time.time()
        
        log_print("🔌 [TTS] Connecting WS...", DEBUG)
        
        try:
            async with websockets.connect(url) as ws:
                await ws.send(json.dumps({"text": text}))
                
                while True:
                    try:
                        msg = await ws.recv()
                        if isinstance(msg, str): # Control Message
                            d = json.loads(msg)
                            if d.get("done"): 
                                dur = d.get("duration_sec", 0)
                                log_print(f"✅ [TTS] Stream Complete. Audio: {dur:.2f}s", INFO)
                                break
                        else: # Audio Data
                            if full_session_audio is not None:
                                full_session_audio.extend(msg)
                                
                            if is_buffering:
                                jitter_buffer.extend(msg)
                                if len(jitter_buffer) >= JITTER_BUFFER_TARGET_BYTES:
                                    # Alignment
                                    if len(jitter_buffer) % 2 != 0:
                                        rem = jitter_buffer[-1:]
                                        play = jitter_buffer[:-1]
                                        jitter_buffer = rem
                                    else:
                                        play = jitter_buffer
                                        jitter_buffer = bytearray()
                                    
                                    # Play accumulated buffer
                                    lat = (time.time() - start_t) * 1000
                                    log_print(f"▶️  [Audio] Starting playback (Latency: {lat:.0f}ms)", INFO)
                                    await self._player.play_audio(np.frombuffer(play, dtype=np.int16))
                                    is_buffering = False
                            else:
                                # Fast path
                                await self._player.play_audio(np.frombuffer(msg, dtype=np.int16))
                                
                    except websockets.exceptions.ConnectionClosed:
                        break
        except Exception as e:
            log_print(f"❌ [TTS] WS Error: {e}", ERROR)
            await self._req_http(text) # Fallback

        # Flush remnant
        if len(jitter_buffer) > 0:
             if len(jitter_buffer) % 2 != 0: jitter_buffer = jitter_buffer[:-1]
             if len(jitter_buffer) > 0:
                 await self._player.play_audio(np.frombuffer(jitter_buffer, dtype=np.int16))

        # Write debug file if enabled
        if full_session_audio and len(full_session_audio) > 0:
            self._save_debug_wav(full_session_audio)

    def _save_debug_wav(self, pcm_data: bytearray):
        """Writes received PCM data to a WAV file."""
        try:
            filename = f"client_debug_{int(time.time())}.wav"
            if len(pcm_data) % 2 != 0: pcm_data = pcm_data[:-1]
            
            with wave.open(filename, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(pcm_data)
            log_print(f"💾 Client Audio Saved: {filename}", INFO)
        except Exception as e:
            log_print(f"⚠️ Failed to save debug WAV: {e}", WARNING)

    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            await self.start(frame)
        elif isinstance(frame, ConversationResetFrame):
            self._buffer.reset()
            if self.session: await self.session.close()
            self.session = aiohttp.ClientSession()
        elif isinstance(frame, TextFrame):
            self._buffer.add_text(frame.text)
        elif isinstance(frame, LLMFullResponseEndFrame):
            text = self._buffer.flush_remaining()
            if text: await self._generate(text, direction)
        await super().process_frame(frame, direction)