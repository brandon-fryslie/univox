import os
import wave
import time
import json
import asyncio
import difflib
import websockets
import re
from loguru import logger
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.frames.frames import Frame, TextFrame, TTSAudioRawFrame, LLMFullResponseEndFrame, LLMFullResponseStartFrame

class LoopbackState:
    def __init__(self):
        self.text_buffer = []
        self.audio_buffer = bytearray()
        self.request_count = 0

class LoopbackTextCatcher(FrameProcessor):
    """Sits BEFORE TTS to intercept TextFrames before they are consumed."""
    def __init__(self, state: LoopbackState):
        super().__init__()
        self.state = state

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        
        if isinstance(frame, LLMFullResponseStartFrame):
            self.state.text_buffer = []
        elif isinstance(frame, TextFrame):
            self.state.text_buffer.append(frame.text)
            
        await self.push_frame(frame, direction)


class LoopbackAudioDumper(FrameProcessor):
    """Sits AFTER TTS to intercept generated Audio and run STT diagnostics."""
    def __init__(self, state: LoopbackState, transport, sample_rate: int = 48000):
        super().__init__()
        self.state = state
        self.transport = transport
        self.sample_rate = sample_rate
        self.enabled = os.getenv("ENABLE_LOOPBACK_DEBUGGER", "false").lower() == "true"
        self.stt_url = os.getenv("STT_LOCAL_SERVER_URL", "ws://univox-stt-sensevoice:9090/v1/audio/transcriptions/ws")
        
        if self.enabled:
            os.makedirs("/app/debug_audio", exist_ok=True)
            logger.warning("🛠️ [Loopback Debugger] ENABLED - Live evaluating TTS output via STT")

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        
        if not self.enabled:
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, LLMFullResponseStartFrame):
            self.state.audio_buffer.clear()
            
        elif isinstance(frame, TTSAudioRawFrame):
            self.state.audio_buffer.extend(frame.audio)
            
        elif isinstance(frame, LLMFullResponseEndFrame):
            self.state.request_count += 1
            # ⚡ FIX: Add a space between joined frames so words don't glue together
            expected_text = " ".join(self.state.text_buffer).strip()
            # Clean up any accidental double spaces
            expected_text = " ".join(expected_text.split())
            audio_data = bytes(self.state.audio_buffer)
            
            if expected_text and len(audio_data) > 0:
                # Spawn non-blocking task so pipeline continues instantly
                asyncio.create_task(self._evaluate_audio(expected_text, audio_data, self.state.request_count))
                
            self.state.audio_buffer.clear()
            
        await self.push_frame(frame, direction)

    async def _evaluate_audio(self, expected_text: str, audio_data: bytes, req_id: int):
        timestamp = int(time.time())
        wav_path = f"/app/debug_audio/req_{req_id}_{timestamp}.wav"
        txt_path = f"/app/debug_audio/req_{req_id}_{timestamp}.txt"
        
        with open(txt_path, "w") as f:
            f.write(expected_text)
            
        with wave.open(wav_path, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2) # 16-bit PCM
            wav_file.setframerate(self.sample_rate)
            wav_file.writeframes(audio_data)

        logger.info(f"🧪 [Loopback Eval | Req {req_id}] Started background STT analysis...")
        
        try:
            # 2. Downsample 48kHz -> 16kHz for SenseVoice (3:1 Native Decimation)
            decimated_audio = bytearray()
            for i in range(0, len(audio_data), 6):
                decimated_audio.extend(audio_data[i:i+2])
            
            # 3. Fire payload at SenseVoice
            async with websockets.connect(self.stt_url) as ws:
                await ws.send(bytes(decimated_audio))
                await ws.send(b"") # EOF Trigger
                
                response = await ws.recv()
                result = json.loads(response)
                actual_text = result.get("text", "").strip()

                # 4. Math & Tagging
                def get_words(text):
                    clean = re.sub(r'[^\w\s]', ' ', text).lower()
                    return clean.split()
                    
                expected_words = get_words(expected_text)
                actual_words = get_words(actual_text)
                
                matcher = difflib.SequenceMatcher(None, expected_words, actual_words)
                
                # ⚡ FIX: Calculate Word Error Rate
                tagged_actual = []
                bad_word_count = 0
                
                for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                    if tag == 'equal':
                        tagged_actual.extend(actual_words[j1:j2])
                    elif tag == 'insert':
                        bad_word_count += (j2 - j1)
                        tagged_actual.extend([f"[halluc: {w}]" for w in actual_words[j1:j2]])
                    elif tag == 'replace':
                        bad_word_count += max((i2 - i1), (j2 - j1))
                        tagged_actual.extend([f"[garbled: {w}]" for w in actual_words[j1:j2]])
                    elif tag == 'delete':
                        bad_word_count += (i2 - i1)
                        pass
                
                word_error_rate = bad_word_count / max(1, len(expected_words))
                annotated_string = " ".join(tagged_actual)
                
                logger.info(f"📊 [Loopback Eval | Req {req_id}] Word Error Rate: {word_error_rate:.2%}")
                logger.info(f"   ┣ 🤖 Expected: {expected_text}")
                logger.info(f"   ┗ 🎤 Tagged  : {annotated_string}")
                
                if word_error_rate > 0.20:
                     logger.warning(f"🚨 [Loopback Eval | Req {req_id}] RESULT: HALLUCINATION/GARBLING DETECTED")
                else:
                     logger.info(f"✅ [Loopback Eval | Req {req_id}] RESULT: AUDIO IS CLEAN")

                # 5. Pipe the exact percentage to the LiveKit UI Dashboard
                payload = json.dumps({
                    "type": "telemetry_hallucination",
                    "timestamp": int(time.time() * 1000),
                    "word_error_rate": word_error_rate * 100
                })
                
                if hasattr(self.transport, "_client") and self.transport._client and self.transport._client.room:
                    await self.transport._client.room.local_participant.publish_data(
                        payload.encode('utf-8'), reliable=True
                    )
                else:
                    logger.warning(f"⚠️ [Loopback Eval | Req {req_id}] Could not publish data: Room not initialized")
                    
        except Exception as e:
            logger.error(f"❌ [Loopback Eval | Req {req_id}] Evaluation failed: {e}")