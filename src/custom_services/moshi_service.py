# ==========================================
# File: src/custom_services/moshi_service.py
# ==========================================
import json
import asyncio
import aiohttp
import websockets
import ssl
from typing import Optional, Any, cast
from loguru import logger
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.frames.frames import (
    AudioRawFrame,
    CancelFrame,
    EndFrame,
    Frame,
    StartFrame,
    TextFrame,
    TranscriptionFrame,  # ⚡ Added to intercept User STT
    InterimTranscriptionFrame,  # ⚡ Added for Real-Time User STT
    TTSAudioRawFrame,
)

import sphn
import numpy as np

class MoshiWebSocketService(FrameProcessor):
    def __init__(self, ws_url: str, router_url: str):
        super().__init__()
        self._ws_url = ws_url
        self._router_url = router_url
        self._ws: Any = None
        self._receive_task: Optional[asyncio.Task] = None
        self._tool_executing = False
        self._sample_rate = 24000 
        
        # ⚡ Native Moshi Codecs
        self._opus_writer = None
        self._opus_reader = None
        
        # Buffer for Moshi frame chunking (Stateful audio accumulator)
        self._audio_buffer = bytearray()
        self._target_samples = 960  # 40ms at 24000Hz (Opus allowed frame size)
        self._bytes_per_sample = 2  # 16-bit PCM
        self._target_bytes = self._target_samples * self._bytes_per_sample
        
        # Buffer for Moshi STT text streaming
        self._moshi_stt_buffer = ""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        """Handle incoming frames from LiveKit (The User's Microphone)."""
        # ⚡ FIX: Await the async super call
        await super().process_frame(frame, direction)

        if isinstance(frame, StartFrame):
            logger.info(f"🔌 [Moshi] Connecting to WebSocket: {self._ws_url}")
            
            # ⚡ FIX: Hard reset old tasks on reconnect. If a user refreshes the browser, 
            # Pipecat sends a new StartFrame without an EndFrame. This prevents multiple 
            # loops from corrupting the Ogg bitstream and panicking the C++ threads.
            if self._receive_task is not None and not self._receive_task.done():
                self._receive_task.cancel()
            if hasattr(self, '_clock_task') and self._clock_task is not None and not self._clock_task.done():
                self._clock_task.cancel()
            if self._ws is not None:
                asyncio.create_task(self._ws.close())
            
            self._opus_writer = sphn.OpusStreamWriter(self._sample_rate)
            self._opus_reader = sphn.OpusStreamReader(self._sample_rate)
            self._audio_buffer.clear()
            
            # ⚡ FIX: Allow self-signed certificates for Moshi's native HTTPS/WSS backend
            ssl_context = None
            if self._ws_url.startswith("wss://"):
                ssl_context = ssl.create_default_context()
                ssl_context.check_hostname = False
                ssl_context.verify_mode = ssl.CERT_NONE

            max_retries = 150
            for attempt in range(max_retries):
                try:
                    # ⚡ FIX: Disable ping_interval. Moshi Rust backend attempts to bincode deserialize 
                    # standard WebSocket Ping frames, which causes the 'unexpected msg type' crash when idle.
                    self._ws = await websockets.connect(self._ws_url, ssl=ssl_context, ping_interval=None)
                    logger.success("✅ [Moshi] Connected to inference engine successfully.")
                    break
                except (ConnectionRefusedError, OSError) as e:
                    if attempt < max_retries - 1:
                        logger.warning(f"⏳ [Moshi] Engine loading weights into VRAM... retrying in 2s ({attempt+1}/{max_retries})")
                        await asyncio.sleep(2)
                    else:
                        logger.error(f"❌ [Moshi] FATAL: Could not connect to engine: {e}")
                        raise
                        
            self._receive_task = asyncio.create_task(self._receive_loop())
            # ⚡ FIX: Launch the audio pacemaker to keep Moshi's clock ticking even during WebRTC silence
            self._clock_task = asyncio.create_task(self._audio_clock_task())
            await self.push_frame(frame, direction)
            
        elif isinstance(frame, AudioRawFrame):
            # 1. Forward raw PCM audio from user to Moshi
            if self._ws is not None and not self._tool_executing:
                # ⚡ FIX: Downsample LiveKit 48kHz to Moshi 24kHz to prevent "demon voice" dropping
                pcm_16 = np.frombuffer(frame.audio, dtype=np.int16)
                if getattr(frame, 'sample_rate', 48000) == 48000:
                    pcm_16 = pcm_16[::2]  # Fast decimation to 24000Hz
                
                self._audio_buffer.extend(pcm_16.tobytes())
                
                if len(self._audio_buffer) > self._target_bytes * 50:
                    del self._audio_buffer[:-self._target_bytes * 50]
            
            # ⚡ FIX: Restore audio flow! Push microphone audio downstream so Pipecat's STT service can transcribe it.
            await self.push_frame(frame, direction)

        elif isinstance(frame, TranscriptionFrame):
            # ⚡ Real-Time User STT: Prints your words as you speak them
            text = frame.text.strip()
            if text:
                logger.info(f"🗣️ [User STT (Real-Time)]: {text}")
            await self.push_frame(frame, direction)

        elif isinstance(frame, TranscriptionFrame):
            # ⚡ User STT Intercept: Read the user's transcript from the pipeline
            text = frame.text.strip()
            if text:
                logger.success(f"🗣️ [User STT]: {text}")
                
                # ⚡ Safe RAG Trigger: Fires ONLY once per user utterance, preventing Moshi DDoS crash
                text_lower = text.lower()
                if "time is it" in text_lower or "day is today" in text_lower or "date is" in text_lower or "today" in text_lower:
                    logger.warning(f"🛑 [Router] Intent detected: '{text}'. Querying RAG...")
                    asyncio.create_task(self._execute_rag_tool("get_time", text))
                    
            await self.push_frame(frame, direction)

        elif isinstance(frame, TextFrame):
            # 1. Catch the pipeline's greeting (or any other text injection)
            if self._ws is not None:
                try:
                    # ⚡ FIX: Moshi Text uses Tag 2 + Bincode varint length
                    prompt_str = json.dumps({"text": frame.text, "action": "set_prompt"})
                    str_bytes = prompt_str.encode('utf-8')
                    length = len(str_bytes)
                    
                    # ⚡ FIX: Revert to clean Moshi protocol (Tag 2 = Text)
                    await self._ws.send(b"\x02" + str_bytes)
                    logger.info(f"🗣️ [Moshi] Injected TextFrame: {frame.text}")
                except Exception as e:
                    logger.error(f"⚠️ [Moshi] Text send error: {e}")

        elif isinstance(frame, (CancelFrame, EndFrame)):
            if self._ws is not None:
                await self._ws.close()
            if self._receive_task is not None:
                self._receive_task.cancel()
            if hasattr(self, '_clock_task') and self._clock_task is not None:
                self._clock_task.cancel()
            await self.push_frame(frame, direction)
        else:
            await self.push_frame(frame, direction)

    async def _audio_clock_task(self):
        """Pacemaker: Ensures Moshi receives exactly 40ms of audio every 40ms to keep the inference clock advancing, even if WebRTC drops packets/DTX."""
        silent_pcm = np.zeros(self._target_samples, dtype=np.float32)
        loop = asyncio.get_event_loop()
        next_wakeup = loop.time()
        
        while True:
            try:
                if self._ws is not None and not self._tool_executing and self._opus_writer is not None:
                    if len(self._audio_buffer) >= self._target_bytes:
                        chunk = self._audio_buffer[:self._target_bytes]
                        del self._audio_buffer[:self._target_bytes]
                        pcm_float = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32768.0
                    else:
                        # Clock starvation! WebRTC dropped packets or DTX is active. Send silence.
                        pcm_float = silent_pcm
                        
                    # ⚡ FIX: Fully drain the C++ encoder channel to prevent thread panic
                    self._opus_writer.append_pcm(pcm_float)
                    while True:
                        opus_bytes = self._opus_writer.read_bytes()
                        if not opus_bytes or len(opus_bytes) == 0:
                            break
                        # ⚡ FIX: Revert to clean Moshi protocol (Tag 1 = Audio)
                        await self._ws.send(b"\x01" + opus_bytes)
                
                # Strict 40ms pacing to avoid drift
                next_wakeup += 0.04
                sleep_time = next_wakeup - loop.time()
                if sleep_time > 0:
                    await asyncio.sleep(sleep_time)
                else:
                    # If we lagged behind, reset the clock to prevent spamming
                    next_wakeup = loop.time()
                    await asyncio.sleep(0.001)
                    
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"⚠️ [Moshi] Clock error: {e}")
                await asyncio.sleep(0.04)

    async def _receive_loop(self):
        """Handle incoming data from Moshi (Audio and Text)."""
        if self._ws is None:
            return
            
        try:
            async for message in self._ws:
                # ⚡ FIX: Match Moshi Client binary protocol (Bincode varint)
                if isinstance(message, bytes) and len(message) > 1:
                    kind = message[0]
                    
                    payload = message[1:]
                    
                    if kind == 1:  # Tag 1 = Audio
                        if not self._tool_executing and self._opus_reader is not None:
                            try:
                                # ⚡ FIX: Fully drain the C++ decoder channel to prevent thread panic
                                self._opus_reader.append_bytes(payload)
                                while True:
                                    pcm_float = self._opus_reader.read_pcm()
                                    # ⚡ FIX: Numpy arrays can be 2D (e.g. 1x0). len() returns 1. 
                                    # We MUST use .size to prevent a fatal infinite loop.
                                    if pcm_float is None or getattr(pcm_float, 'size', len(pcm_float)) == 0:
                                        break
                                        
                                    # ⚡ TELEMETRY: Print a heartbeat every 50 frames (approx 2 seconds) of audio
                                    if not hasattr(self, '_rx_audio_frames'):
                                        self._rx_audio_frames = 0
                                    self._rx_audio_frames += 1
                                    if self._rx_audio_frames % 50 == 0:
                                        logger.info(f"🔊 [Moshi RX] Audio is actively streaming to your speaker...")

                                    pcm_int16 = (pcm_float * 32768.0).astype(np.int16).tobytes()
                                    out_frame = TTSAudioRawFrame(
                                        audio=pcm_int16, 
                                        sample_rate=self._sample_rate, 
                                        num_channels=1
                                    )
                                    await self.push_frame(out_frame, FrameDirection.DOWNSTREAM)
                            except Exception as e:
                                logger.error(f"⚠️ [Moshi] Opus decode error: {e}")
                                
                    elif kind == 2:  # Tag 2 = Text
                        try:
                            text_data = payload.decode('utf-8', errors='ignore')
                            if text_data:
                                # Strip JSON wrapping if Moshi backend uses it
                                if "{" in text_data and "}" in text_data:
                                    try:
                                        parsed = json.loads(text_data)
                                        text_data = parsed.get("text", "")
                                    except ValueError:
                                        pass
                                        
                                if text_data:
                                    self._moshi_stt_buffer += text_data
                                    
                                    # Print complete sentence when Moshi uses punctuation or a newline
                                    if any(p in text_data for p in [".", "?", "!", "\n"]):
                                        clean_text = self._moshi_stt_buffer.strip()
                                        if clean_text:
                                            logger.success(f"🤖 [Moshi STT]: {clean_text}")
                                            await self.push_frame(TextFrame(clean_text), FrameDirection.DOWNSTREAM)
                                        self._moshi_stt_buffer = ""
                        except Exception:
                            pass

                    elif kind == 3:  # ⚡ FIX: Tag 3 = Moshi's Native User STT (Your Voice!)
                        try:
                            text_data = payload.decode('utf-8', errors='ignore')
                            if text_data:
                                if "{" in text_data and "}" in text_data:
                                    try:
                                        parsed = json.loads(text_data)
                                        text_data = parsed.get("text", "")
                                    except ValueError:
                                        pass
                                        
                                if text_data:
                                    if not hasattr(self, '_user_stt_buffer'):
                                        self._user_stt_buffer = ""
                                    self._user_stt_buffer += text_data
                                    
                                    if any(p in text_data for p in [".", "?", "!", "\n"]):
                                        clean_text = self._user_stt_buffer.replace('\n', ' ').strip()
                                        if clean_text:
                                            logger.success(f"🗣️ [User STT]: {clean_text}")
                                            
                                            # ⚡ Safe RAG Trigger: Fires only when you finish a sentence
                                            text_lower = clean_text.lower()
                                            if "time is it" in text_lower or "day is today" in text_lower or "date is" in text_lower or "today" in text_lower:
                                                logger.warning(f"🛑 [Router] Intent detected: '{clean_text}'. Querying RAG...")
                                                asyncio.create_task(self._execute_rag_tool("get_time", clean_text))
                                                
                                        self._user_stt_buffer = ""
                        except Exception:
                            pass

        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error(f"❌ [Moshi] WebSocket receive error: {e}")

    async def _execute_rag_tool(self, intent: str, query: str):
        """The LlamaIndex sidecar task."""
        self._tool_executing = True
        logger.info(f"🧠 [Router] Executing LlamaIndex tool: {intent}")
        
        try:
            async with aiohttp.ClientSession() as session:
                payload = {"intent": intent, "query": query}
                async with session.post(f"{self._router_url}/api/tools/rag", json=payload) as resp:
                    if resp.status == 200:
                        result = await resp.json()
                        spoken_text = result["spoken_text"]
                        telemetry = result["telemetry"]
                        
                        logger.success(f"📊 [Telemetry] {json.dumps(telemetry, indent=2)}")
                        
                        if self._ws is not None:
                            # ⚡ FIX: Moshi Text uses Tag 2 + Bincode varint length
                            prompt_str = json.dumps({"text": spoken_text, "action": "set_prompt"})
                            str_bytes = prompt_str.encode('utf-8')
                            length = len(str_bytes)
                            
                            # ⚡ FIX: Revert to clean Moshi protocol (Tag 2 = Text)
                            prompt_msg = b'\x02' + prompt_str.encode('utf-8')
                            await self._ws.send(prompt_msg)
                            logger.info(f"💉 [Router] Injected RAG data into Moshi.")
                    else:
                        logger.error(f"⚠️ [Router] API returned {resp.status}")
                        
        except Exception as e:
            logger.error(f"❌ [Router] Execution failed: {e}")
            
        finally:
            self._tool_executing = False