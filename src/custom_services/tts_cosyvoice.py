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
import logging
from datetime import datetime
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

JITTER_BUFFER_TARGET_BYTES = 11025
SAMPLE_RATE = 22050

# Local logging helper with Milliseconds
def _log(message: str, level=INFO):
    """Logs with precise millisecond timestamps."""
    now = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    # We prefix our local timestamp to the standard log_print
    # e.g. [14:20:15.123] [INFO] Message...
    print(f"[{now}] [{level}] {message}")

class TextBufferManager:
    def __init__(self):
        self._pending_text: str = ""
        self._sent_hashes: set = set()

    def add_text(self, text: str):
        if not text: return
        h = hashlib.md5(re.sub(r'\s+', ' ', text.lower()).encode()).hexdigest()
        if h not in self._sent_hashes:
            self._pending_text += text

    def flush_remaining(self) -> Optional[str]:
        if not self._pending_text: return None
        text = self._pending_text
        self._pending_text = ""
        h = hashlib.md5(re.sub(r'\s+', ' ', text.lower()).encode()).hexdigest()
        self._sent_hashes.add(h)
        if len(self._sent_hashes) > 50: self._sent_hashes.pop()
        return text

    def reset(self):
        self._pending_text = ""

class DirectAudioPlayer:
    def __init__(self):
        self._stream = None
        self._available = False
        
    async def initialize(self):
        try:
            import sounddevice as sd
            self._available = True
            self._stream = sd.OutputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype='int16', 
                latency='low', blocksize=0
            )
            self._stream.start()
            _log("✅ [Audio] Gapless OutputStream initialized", SUCCESS)
        except Exception as e:
            self._available = False
            _log(f"⚠️  [Audio] Output init failed: {e}", WARNING)
            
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
                _log(f"⚠️  [Audio] Write error: {e}", WARNING)

class CosyVoiceTTSService(FrameProcessor):
    def __init__(self, api_url, speaking_state=None, **kwargs):
        super().__init__(**kwargs)
        self.api_url = api_url
        self._buffer = TextBufferManager()
        self._player = DirectAudioPlayer()
        self._cb = CircuitBreaker("tts", failure_threshold=3, recovery_timeout=30)
        self._bh = Bulkhead("tts", max_concurrent=1, max_queue=5)
        self._speaking = speaking_state if speaking_state else {}
        self._lock = asyncio.Lock()
        self.session = None
        _log(f"✅ [TTS] Client configured: {api_url}", SUCCESS)

    async def start(self, frame: StartFrame):
        self.session = aiohttp.ClientSession()
        await self._player.initialize()

    async def stop(self):
        await self._player.shutdown()
        if self.session: await self.session.close()

    async def _generate(self, text: str, direction):
        _log(f"🗣️  [TTS] Synthesizing: '{text[:200]}...'", INFO)
        
        async def _exec():
            await self.push_frame(TTSStartedFrame(), direction)
            async with self._lock: self._speaking["is_speaking"] = True
            
            if TTS_USE_WEBSOCKET:
                await self._stream_ws(text, direction)
            else:
                await self._req_http(text, direction)
                
            async with self._lock: self._speaking["is_speaking"] = False
            await self.push_frame(TTSStoppedFrame(), direction)

        try:
            await self._bh.execute(_exec())
        except BulkheadFullError:
            _log("⚠️  [TTS] Dropped request (busy)", WARNING)

    async def _req_http(self, text, direction):
        try:
            async with self.session.post(self.api_url, json={"text": text}) as r:
                if r.status != 200: return
                async for chunk in r.content.iter_chunked(4096):
                    if len(chunk) > 100:
                        data = np.frombuffer(chunk, dtype=np.int16)
                        await self._player.play_audio(data)
        except Exception as e:
            _log(f"❌ [TTS] HTTP Error: {e}", ERROR)

    async def _stream_ws(self, text, direction):
        url = self.api_url.replace('http', 'ws').replace('/v1/audio/speech', '/v1/audio/speech/stream')
        jitter_buffer = bytearray()
        is_buffering = True
        start_t = time.time()
        
        full_session_audio = bytearray() if TTS_CLIENT_DEBUG_WRITE_AUDIO else None
        
        _log(f"🔌 [TTS] Connecting WS...", DEBUG)
        
        try:
            async with websockets.connect(url) as ws:
                conn_time = (time.time() - start_t) * 1000
                _log(f"✅ [TTS] WS Connected in {conn_time:.0f}ms", INFO)
                
                await ws.send(json.dumps({"text": text}))
                gen_start = time.time()
                
                while True:
                    try:
                        msg = await ws.recv()
                        if isinstance(msg, str): 
                            d = json.loads(msg)
                            if d.get("done"): 
                                dur = d.get("duration_sec", 0)
                                _log(f"✅ [TTS] Stream Complete. Audio: {dur:.2f}s", INFO)
                                break
                        else: 
                            if full_session_audio is not None: full_session_audio.extend(msg)
                            
                            if is_buffering:
                                jitter_buffer.extend(msg)
                                if len(jitter_buffer) >= JITTER_BUFFER_TARGET_BYTES:
                                    if len(jitter_buffer) % 2 != 0:
                                        rem = jitter_buffer[-1:]
                                        play = jitter_buffer[:-1]
                                        jitter_buffer = rem
                                    else:
                                        play = jitter_buffer
                                        jitter_buffer = bytearray()
                                    
                                    lat = (time.time() - gen_start) * 1000
                                    _log(f"▶️  [Audio] Playback Started (Latency: {lat:.0f}ms)", INFO)
                                    await self._player.play_audio(np.frombuffer(play, dtype=np.int16))
                                    is_buffering = False
                            else:
                                await self._player.play_audio(np.frombuffer(msg, dtype=np.int16))
                                
                    except websockets.exceptions.ConnectionClosed:
                        break
        except Exception as e:
            _log(f"❌ [TTS] WS Error: {e}", ERROR)
            await self._req_http(text, direction)

        if len(jitter_buffer) > 0:
             if len(jitter_buffer) % 2 != 0: jitter_buffer = jitter_buffer[:-1]
             if len(jitter_buffer) > 0:
                 await self._player.play_audio(np.frombuffer(jitter_buffer, dtype=np.int16))

        if full_session_audio:
            self._save_debug_wav(full_session_audio)

    def _save_debug_wav(self, pcm_data: bytearray):
        try:
            filename = f"client_debug_{int(time.time())}.wav"
            if len(pcm_data) % 2 != 0: pcm_data = pcm_data[:-1]
            with wave.open(filename, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(pcm_data)
            _log(f"💾 Client Audio Saved: {filename}", INFO)
        except Exception as e:
            _log(f"⚠️ Failed to save debug WAV: {e}", WARNING)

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