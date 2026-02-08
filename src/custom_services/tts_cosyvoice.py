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
from abc import ABC, abstractmethod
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
TTS_DEFAULT_CODEC = os.getenv("TTS_DEFAULT_CODEC", "opus").lower() # 'opus' or 'pcm'
JITTER_BUFFER_TARGET_BYTES = int(os.getenv("TTS_JITTER_BUFFER_BYTES", "4096"))

# Resilience Settings (Fetched from env)
TTS_FAILURE_THRESHOLD = int(os.getenv("TTS_FAILURE_THRESHOLD", "3"))
TTS_RECOVERY_TIMEOUT = float(os.getenv("TTS_RECOVERY_TIMEOUT", "30"))
TTS_MAX_CONCURRENT = int(os.getenv("TTS_MAX_CONCURRENT", "1"))
TTS_MAX_QUEUE = int(os.getenv("TTS_MAX_QUEUE", "5"))

def _log(message: str, level=INFO):
    now = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    print(f"[{now}] [{level}] {message}")

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 📦 CODEC STRATEGIES
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class CodecDecoder(ABC):
    @abstractmethod
    def decode(self, chunk: bytes) -> np.ndarray: pass
    @abstractmethod
    def get_sample_rate(self) -> int: pass

class PcmDecoder(CodecDecoder):
    def get_sample_rate(self): return 22050
    def decode(self, chunk: bytes) -> np.ndarray:
        return np.frombuffer(chunk, dtype=np.int16)

class OpusDecoder(CodecDecoder):
    def __init__(self):
        try:
            import opuslib
            self.decoder = opuslib.Decoder(24000, 1)
        except ImportError:
            _log("❌ opuslib not found. Install it for OPUS support.", ERROR)
            raise
    
    def get_sample_rate(self): return 24000
    
    def decode(self, chunk: bytes) -> np.ndarray:
        try:
            decoded = self.decoder.decode(chunk, 480) # 20ms frame
            return np.frombuffer(decoded, dtype=np.int16)
        except Exception as e:
            _log(f"Opus decode error: {e}", WARNING)
            return np.array([], dtype=np.int16)

def get_decoder(codec_name: str) -> CodecDecoder:
    if codec_name == 'opus': return OpusDecoder()
    return PcmDecoder()

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 🛠️ UTILS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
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
        self._current_rate = 0
        
    async def initialize(self, sample_rate: int):
        if self._stream and self._current_rate == sample_rate: return
        await self.shutdown()
        try:
            import sounddevice as sd
            self._available = True
            self._current_rate = sample_rate
            self._stream = sd.OutputStream(
                samplerate=sample_rate, channels=1, dtype='int16', 
                latency='low', blocksize=1024
            )
            self._stream.start()
            _log(f"✅ [Audio] Output Stream started @ {sample_rate}Hz", SUCCESS)
        except Exception as e:
            self._available = False
            _log(f"⚠️  [Audio] Output init failed: {e}", WARNING)
            
    async def shutdown(self):
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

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
        self._session_lock = asyncio.Lock()
        self.session = None
        
        # Initialize Strategy
        self.codec_name = TTS_DEFAULT_CODEC
        try:
            self.decoder = get_decoder(self.codec_name)
        except Exception:
            _log(f"⚠️ Failed to load {self.codec_name}, falling back to PCM", WARNING)
            self.codec_name = "pcm"
            self.decoder = get_decoder("pcm")
            
        _log(f"✅ [TTS] Service Configured", SUCCESS)
        _log(f"   🔗 Endpoint: {api_url}", INFO)
        _log(f"   🎧 Codec:    {self.codec_name.upper()}", INFO)
        _log(f"   🎼 Rate:     {self.decoder.get_sample_rate()}Hz", INFO)

    async def _ensure_session(self) -> aiohttp.ClientSession:
        """Ensure the HTTP session exists and is not closed. Creates a new session if needed."""
        async with self._session_lock:
            if self.session is None or self.session.closed:
                self.session = aiohttp.ClientSession()
        return self.session

    async def start(self, frame: StartFrame):
        await self._ensure_session()
        await self._player.initialize(self.decoder.get_sample_rate())

    async def stop(self):
        await self._player.shutdown()
        if self.session and not self.session.closed:
            await self.session.close()
            self.session = None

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
            session = await self._ensure_session()
            async with session.post(self.api_url, json={"text": text}) as r:
                if r.status != 200: return
                async for chunk in r.content.iter_chunked(4096):
                    if len(chunk) > 100:
                        data = np.frombuffer(chunk, dtype=np.int16)
                        await self._player.play_audio(data)
        except Exception as e:
            _log(f"❌ [TTS] HTTP Error: {e}", ERROR)

    async def _stream_ws(self, text, direction):
        url = self.api_url.replace('http', 'ws').replace('/v1/audio/speech', '/v1/audio/speech/stream')
        jitter_buffer = [] 
        full_session_audio = bytearray() if TTS_CLIENT_DEBUG_WRITE_AUDIO else None
        
        is_buffering = True
        buffered_samples = 0
        start_t = time.time()
        
        _log(f"🔌 [TTS] Connecting WS...", DEBUG)
        
        try:
            async with websockets.connect(url) as ws:
                conn_time = (time.time() - start_t) * 1000
                _log(f"✅ [TTS] WS Connected in {conn_time:.0f}ms", INFO)
                
                # Send codec so server knows we are ready for it (though server defaults to env)
                await ws.send(json.dumps({"text": text, "codec": self.codec_name}))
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
                            
                            audio_chunk = self.decoder.decode(msg)
                            if len(audio_chunk) == 0: continue

                            if is_buffering:
                                jitter_buffer.append(audio_chunk)
                                buffered_samples += len(audio_chunk)
                                # Use env var for Jitter Buffer Size
                                if (buffered_samples * 2) >= JITTER_BUFFER_TARGET_BYTES:
                                    lat = (time.time() - gen_start) * 1000
                                    _log(f"▶️  [Audio] Playback Started (Latency: {lat:.0f}ms)", INFO)
                                    for chunk in jitter_buffer:
                                        await self._player.play_audio(chunk)
                                    jitter_buffer = []
                                    is_buffering = False
                            else:
                                await self._player.play_audio(audio_chunk)
                                
                    except websockets.exceptions.ConnectionClosed:
                        break
        except Exception as e:
            _log(f"❌ [TTS] WS Error: {e}", ERROR)
            await self._req_http(text, direction)

        for chunk in jitter_buffer:
             await self._player.play_audio(chunk)

        if full_session_audio:
            self._save_debug_wav(full_session_audio)

    def _save_debug_wav(self, raw_bytes: bytearray):
        if self.codec_name != "pcm": return
        try:
            filename = f"client_debug_{int(time.time())}.wav"
            with wave.open(filename, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self.decoder.get_sample_rate())
                wf.writeframes(raw_bytes)
            _log(f"💾 Client Audio Saved: {filename}", INFO)
        except Exception as e:
            _log(f"⚠️ Failed to save debug WAV: {e}", WARNING)

    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            await self.start(frame)
        elif isinstance(frame, ConversationResetFrame):
            self._buffer.reset()
            if self.session and not self.session.closed:
                await self.session.close()
                self.session = None
            await self._ensure_session()
        elif isinstance(frame, TextFrame):
            self._buffer.add_text(frame.text)
        elif isinstance(frame, LLMFullResponseEndFrame):
            text = self._buffer.flush_remaining()
            if text: await self._generate(text, direction)
        await super().process_frame(frame, direction)