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
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, AsyncIterator
from enum import Enum
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    Frame, TextFrame, StartFrame, LLMFullResponseEndFrame, TTSStartedFrame, TTSStoppedFrame
)
from .stt_sensevoice import ConversationResetFrame
from ..utils import log_print, get_timestamp, INFO, DEBUG, WARNING, ERROR, SUCCESS
from ..resilience.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError, CircuitBreakerConfig
from ..resilience.bulkhead import Bulkhead, BulkheadFullError, BulkheadConfig

# Configuration
TTS_TIMEOUT = int(os.getenv("TTS_TIMEOUT", "60"))
TTS_USE_WEBSOCKET = os.getenv("TTS_USE_WEBSOCKET", "true").lower() == "true"
TTS_CLIENT_DEBUG_WRITE_AUDIO = os.getenv("TTS_CLIENT_DEBUG_WRITE_AUDIO", "false").lower() == "true"

# Optimized buffer settings
MAX_BUFFER_SIZE = int(os.getenv("TTS_MAX_BUFFER_SIZE", "200"))
BUFFER_TIMEOUT_SECONDS = float(os.getenv("TTS_BUFFER_TIMEOUT", "0.3"))

class TextBufferManager:
    def __init__(self):
        self._pending_text: str = ""
        self._sent_hashes: set = set()

    def _compute_hash(self, text: str) -> str:
        return hashlib.md5(re.sub(r'\s+', ' ', text.lower()).encode()).hexdigest()

    def add_text(self, text: str):
        if not text: return
        self._pending_text += text
        if self._compute_hash(self._pending_text.strip()) in self._sent_hashes:
            self._pending_text = ""

    def flush_remaining(self) -> Optional[str]:
        if not self._pending_text: return None
        text = self._pending_text
        self._pending_text = ""
        if text.strip() and self._compute_hash(text) not in self._sent_hashes:
            self._sent_hashes.add(self._compute_hash(text))
            if len(self._sent_hashes) > 100: self._sent_hashes = set(list(self._sent_hashes)[-50:])
            return text
        return None

    def reset(self):
        self._pending_text = ""

class DirectAudioPlayer:
    """
    Optimized audio player using sounddevice OutputStream for GAP-FREE playback.
    """
    def __init__(self):
        self._stream = None
        self._audio_queue = queue.Queue()
        self._sounddevice_available = False
        self._sample_rate = 22050
        
    async def initialize(self):
        try:
            import sounddevice as sd
            self._sounddevice_available = True
            
            # Start the output stream
            # Latency 'low' helps, but blocksize is key.
            self._stream = sd.OutputStream(
                samplerate=self._sample_rate,
                channels=1,
                dtype='int16',
                latency='low'
            )
            self._stream.start()
            log_print("✅ Audio Stream Started (Gapless Mode)", SUCCESS)
            
        except Exception as e:
            self._sounddevice_available = False
            log_print(f"⚠️  Audio Output Error: {e}", WARNING)
            
    async def shutdown(self):
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    async def play_audio(self, audio_data: np.ndarray, sample_rate: int):
        """Writes audio data to the open stream."""
        if self._sounddevice_available and self._stream:
            try:
                # sounddevice expects contiguous arrays
                if not audio_data.flags['C_CONTIGUOUS']:
                    audio_data = np.ascontiguousarray(audio_data)
                
                # Write to stream (blocking call, but short durations)
                self._stream.write(audio_data)
            except Exception as e:
                log_print(f"⚠️  Stream Write Error: {e}", WARNING)

class CosyVoiceTTSService(FrameProcessor):
    def __init__(self, api_url="http://localhost:9001/v1/audio/speech", speaking_state=None, **kwargs):
        super().__init__(**kwargs)
        self.api_url = api_url
        self._buffer_manager = TextBufferManager()
        self._audio_player = DirectAudioPlayer()
        self._circuit_breaker = CircuitBreaker("tts_cosyvoice", failure_threshold=3, recovery_timeout=30)
        self._bulkhead = Bulkhead("tts_cosyvoice", max_concurrent=1, max_queue=5)
        self._speaking_state = speaking_state if speaking_state is not None else {}
        self._speaking_lock = asyncio.Lock()
        self.session = None
        self.is_f5 = ":9002" in self.api_url
        log_print(f"✅ TTS Client Configured: {self.api_url}", SUCCESS)

    async def start(self, frame: StartFrame):
        self.session = aiohttp.ClientSession()
        await self._audio_player.initialize()
        
        try:
            base_url = self.api_url.split("/v1")[0]
            health_url = f"{base_url}/health"
            async with self.session.get(health_url) as resp:
                if resp.status == 200: log_print(f"✅ TTS Server healthy: {health_url}", SUCCESS)
                else: log_print(f"⚠️  TTS Server health check failed: {resp.status}", WARNING)
        except Exception as e:
             log_print(f"⚠️  Could not connect to TTS server: {e}", WARNING)

    async def stop(self):
        await self._audio_player.shutdown()
        if self.session: await self.session.close()

    async def _generate_audio(self, text: str, direction):
        log_print(f"🎵 _generate_audio called with text: {text[:80]}...", INFO)
        
        async def _do_generate():
            await self.push_frame(TTSStartedFrame(), direction)
            async with self._speaking_lock: self._speaking_state["is_speaking"] = True
            
            if TTS_USE_WEBSOCKET:
                await self._circuit_breaker.call(self._generate_audio_websocket, text, direction)
            else:
                await self._circuit_breaker.call(self._generate_audio_http, text, direction)
                
            async with self._speaking_lock: self._speaking_state["is_speaking"] = False
            await self.push_frame(TTSStoppedFrame(), direction)

        try:
            await self._bulkhead.execute(_do_generate())
        except BulkheadFullError:
            log_print("⚠️  TTS Busy, skipping", WARNING)

    async def _generate_audio_http(self, text: str, direction):
        try:
            async with self.session.post(self.api_url, json={"text": text}) as resp:
                if resp.status != 200: return
                audio_buffer = bytearray()
                async for chunk in resp.content.iter_chunked(4096):
                    audio_buffer.extend(chunk)
                    if len(audio_buffer) >= 8192:
                        data = np.frombuffer(audio_buffer, dtype=np.int16)
                        await self._audio_player.play_audio(data, 22050)
                        audio_buffer = bytearray()
        except Exception as e:
            log_print(f"❌ HTTP TTS Error: {e}", ERROR)

    async def _generate_audio_websocket(self, text: str, direction):
        JITTER_BUFFER_SIZE = 22050 
        ws_url = self.api_url.replace('http', 'ws').replace('/v1/audio/speech', '/v1/audio/speech/stream')
        audio_buffer = bytearray()
        
        log_print("🔌 Connecting to WebSocket...", INFO)
        try:
            async with websockets.connect(ws_url) as ws:
                await ws.send(json.dumps({"text": text}))
                while True:
                    try:
                        msg = await ws.recv()
                        if isinstance(msg, str):
                            data = json.loads(msg)
                            if data.get("done"): break
                            elif data.get("error"):
                                log_print(f"❌ Server Error: {data['error']}", ERROR)
                                break
                        else:
                            audio_buffer.extend(msg)
                            # Jitter Buffer: Pre-fill buffer then stream
                            if len(audio_buffer) >= JITTER_BUFFER_SIZE:
                                if len(audio_buffer) % 2 != 0: 
                                    play_buffer = audio_buffer[:-1]
                                    audio_buffer = audio_buffer[-1:]
                                else:
                                    play_buffer = audio_buffer
                                    audio_buffer = bytearray()
                                    
                                data = np.frombuffer(play_buffer, dtype=np.int16)
                                # This is now streaming, not chunk-based playback
                                await self._audio_player.play_audio(data, 22050)
                                JITTER_BUFFER_SIZE = 4096 
                                
                    except websockets.exceptions.ConnectionClosedOK:
                        break
                    except websockets.exceptions.ConnectionClosed:
                        break
        except Exception as e:
            log_print(f"❌ WebSocket Error: {e}", ERROR)
            await self._generate_audio_http(text, direction)

        if len(audio_buffer) > 0:
            if len(audio_buffer) % 2 != 0: audio_buffer = audio_buffer[:-1]
            if len(audio_buffer) > 0:
                data = np.frombuffer(audio_buffer, dtype=np.int16)
                await self._audio_player.play_audio(data, 22050)

    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            await self.start(frame)
        elif isinstance(frame, ConversationResetFrame):
            self._buffer_manager.reset()
            if self.session: await self.session.close()
            self.session = aiohttp.ClientSession()
        elif isinstance(frame, TextFrame):
            self._buffer_manager.add_text(frame.text)
        elif isinstance(frame, LLMFullResponseEndFrame):
            log_print("📋 LLM Response End Frame received - flushing TTS buffer", INFO)
            text = self._buffer_manager.flush_remaining()
            if text: await self._generate_audio(text, direction)
        
        await super().process_frame(frame, direction)