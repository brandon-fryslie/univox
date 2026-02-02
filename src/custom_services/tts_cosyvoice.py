import os
import asyncio
import aiohttp
import websockets
import json
import re
import time
import hashlib
import numpy as np
import threading
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, AsyncIterator
from enum import Enum
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    Frame, TextFrame, StartFrame, LLMFullResponseEndFrame, TTSStartedFrame, TTSStoppedFrame
)

# Import the custom frame from STT service
from .stt_sensevoice import ConversationResetFrame

# Import utility functions for timestamped logging
from ..utils import log_print, get_timestamp, INFO, DEBUG, WARNING, ERROR, SUCCESS

# Load TTS timeout from environment (default: 30s, F5: 300s)
TTS_TIMEOUT = int(os.getenv("TTS_TIMEOUT", "30"))

# Enable WebSocket streaming for TTS (set to false to use HTTP POST)
TTS_USE_WEBSOCKET = os.getenv("TTS_USE_WEBSOCKET", "true").lower() == "true"

# Optimized buffer settings for better responsiveness
MAX_BUFFER_SIZE = int(os.getenv("TTS_MAX_BUFFER_SIZE", "150"))  # Further reduced for faster response
BUFFER_TIMEOUT_SECONDS = float(os.getenv("TTS_BUFFER_TIMEOUT", "0.5"))  # Further reduced for lower latency
MIN_BUFFER_SIZE_FOR_TIMEOUT = int(os.getenv("TTS_MIN_BUFFER_SIZE", "30"))  # Lower threshold for faster flushing

# Streaming chunk size for real-time audio delivery
STREAMING_CHUNK_SIZE = int(os.getenv("TTS_STREAMING_CHUNK_SIZE", "2048"))

# Enable direct audio streaming (bypass file I/O)
ENABLE_DIRECT_STREAMING = os.getenv("TTS_DIRECT_STREAMING", "true").lower() == "true"

# Pre-allocated audio buffer size to reduce memory allocations
AUDIO_BUFFER_SIZE = int(os.getenv("TTS_AUDIO_BUFFER_SIZE", "65536"))  # 64KB pre-allocated buffer


class SentenceBoundary(Enum):
    """Types of sentence/idea boundaries in natural language."""
    STRONG = "strong"      # Full stop, question mark, exclamation (definite end)
    MEDIUM = "medium"      # Colon, semicolon (likely break)
    WEAK = "weak"          # Comma, dash (possible break in long sentences)


@dataclass
class BufferSegment:
    """Represents a segment of buffered text with metadata."""
    text: str
    boundary_type: Optional[SentenceBoundary] = None
    is_complete_sentence: bool = False
    timestamp: float = field(default_factory=time.time)
    char_count: int = field(default=0)
    
    def __post_init__(self):
        if self.char_count == 0:
            self.char_count = len(self.text)


class TextBufferManager:
    """
    Intelligent text buffering manager that handles sentence boundaries,
    prevents duplicates, and optimizes TTS request timing.
    """
    
    # Patterns for sentence boundary detection
    SENTENCE_END_PATTERN = re.compile(r'[.!?。！？…]+["\'\)\]]?\s*')
    STRONG_BOUNDARY_PATTERN = re.compile(r'[.!?。！？]+["\'\)\]]?\s+')
    MEDIUM_BOUNDARY_PATTERN = re.compile(r'[:;：；]\s+')
    WEAK_BOUNDARY_PATTERN = re.compile(r'[,，、-]\s+')
    
    # Common abbreviations that end with periods but aren't sentence endings
    ABBREVIATIONS = {
        'mr.', 'mrs.', 'ms.', 'miss.', 'dr.', 'prof.', 
        'sr.', 'jr.', 'st.', 'ave.', 'blvd.', 'rd.',
        'etc.', 'e.g.', 'i.e.', 'viz.', 'vs.', 'cf.',
        'vol.', 'vols.', 'inc.', 'ltd.', 'jr.', 'sr.',
        'jan.', 'feb.', 'mar.', 'apr.', 'jun.', 'jul.',
        'aug.', 'sep.', 'sept.', 'oct.', 'nov.', 'dec.',
        'a.m.', 'p.m.', 'e.m.', 'no.', 'al.',
    }
    
    def __init__(
        self,
        max_buffer_size: int = MAX_BUFFER_SIZE,
        min_buffer_size: int = MIN_BUFFER_SIZE_FOR_TIMEOUT,
        timeout_seconds: float = BUFFER_TIMEOUT_SECONDS
    ):
        self.max_buffer_size = max_buffer_size
        self.min_buffer_size = min_buffer_size
        self.timeout_seconds = timeout_seconds
        
        # Internal state
        self._segments: List[BufferSegment] = []
        self._sent_hashes: set = set()
        self._last_send_time: float = 0
        self._pending_text: str = ""
        self._last_processed_index: int = 0
        
    def _normalize_text(self, text: str) -> str:
        """Normalize text for deduplication."""
        # Remove extra whitespace, lowercase
        # Keep alphanumeric characters (letters AND digits) and whitespace
        # Use a simpler approach: just collapse multiple spaces to single space
        # and lowercase - DON'T strip leading/trailing spaces or remove punctuation
        # because that can cause deduplication issues with partial text
        normalized = re.sub(r'\s+', ' ', text.lower())
        return normalized
    
    def _compute_hash(self, text: str) -> str:
        """Compute a hash for deduplication."""
        normalized = self._normalize_text(text)
        return hashlib.md5(normalized.encode()).hexdigest()
    
    def _is_duplicate(self, text: str) -> bool:
        """Check if text has already been sent."""
        text_hash = self._compute_hash(text)
        return text_hash in self._sent_hashes
    
    def _mark_sent(self, text: str) -> None:
        """Mark text as sent to prevent duplicates."""
        text_hash = self._compute_hash(text)
        self._sent_hashes.add(text_hash)
        # Keep only last 100 hashes to prevent unbounded growth
        if len(self._sent_hashes) > 100:
            self._sent_hashes = set(list(self._sent_hashes)[-50:])
    
    def _is_sentence_ending(self, text: str, position: int) -> bool:
        """
        Check if there's a sentence boundary at the given position.
        Handles abbreviations and edge cases.
        """
        # Look back for potential abbreviation
        lookback_start = max(0, position - 10)
        lookback = text[lookback_start:position].lower()
        
        # Check if this looks like an abbreviation
        words = lookback.replace(',', ' ').split()
        if words:
            last_word = words[-1].lower()
            if last_word in self.ABBREVIATIONS and position < len(text):
                next_char = text[position:position+1]
                # Check if next char is lowercase (likely continued sentence)
                if next_char.islower():
                    return False
        
        # Check for decimal numbers (e.g., "3.14")
        if position > 0:
            char_before = text[position - 1]
            if char_before.isdigit() and position < len(text):
                char_after = text[position]
                if char_after.isdigit():
                    return False
        
        return True
    
    def _find_boundary_position(self, text: str) -> Tuple[Optional[int], Optional[SentenceBoundary]]:
        """
        Find the best position to split text based on sentence boundaries.
        Returns (position, boundary_type) or (None, None) if no good boundary found.
        """
        # Look for strong boundaries first
        for match in self.STRONG_BOUNDARY_PATTERN.finditer(text):
            end_pos = match.end() - 1  # -1 because the pattern includes trailing space
            if self._is_sentence_ending(text, end_pos):
                return match.end(), SentenceBoundary.STRONG
        
        # Look for medium boundaries
        for match in self.MEDIUM_BOUNDARY_PATTERN.finditer(text):
            if len(text[:match.end()]) >= 20:  # Reduced from 30 for more frequent breaks
                return match.end(), SentenceBoundary.MEDIUM
        
        # For long buffers, accept weaker boundaries
        if len(text) >= self.max_buffer_size:
            for match in self.WEAK_BOUNDARY_PATTERN.finditer(text):
                if len(text[:match.end()]) >= 30:  # Minimum context needed
                    return match.end(), SentenceBoundary.WEAK
        
        return None, None
    
    def add_text(self, text: str):
        """
        Add text to buffer for later TTS synthesis.
        
        TTS is only sent on LLMFullResponseEndFrame, so this method
        accumulates all text without splitting or returning anything.
        
        Args:
            text: Text to add to buffer
        """
        if not text:
            return
        
        # Add text to buffer - preserve spaces between words
        self._pending_text += text
        
        # Check for duplicates
        if self._is_duplicate(self._pending_text.strip()):
            # Clear pending if it's a duplicate
            self._pending_text = ""
            return
        
        # Note: We no longer check for sentence boundaries or buffer size limits
        # All text is accumulated until LLMFullResponseEndFrame is received
    
    def should_flush_on_timeout(self) -> Optional[str]:
        """
        Check if we should flush the buffer due to timeout.
        Returns text to send or None.
        """
        if not self._pending_text or len(self._pending_text) < self.min_buffer_size:
            return None
        
        time_since_last = time.time() - self._last_send_time if self._last_send_time else float('inf')
        
        # Only flush if timeout has passed AND we haven't sent recently
        if time_since_last >= self.timeout_seconds:
            text_to_send = self._pending_text.strip()
            if text_to_send and not self._is_duplicate(text_to_send):
                self._mark_sent(text_to_send)
                self._pending_text = ""
                self._last_send_time = time.time()
                return text_to_send
            else:
                self._pending_text = ""
        
        return None
    
    def flush_remaining(self) -> Optional[str]:
        """Get any remaining text in the buffer."""
        if not self._pending_text:
            return None
        
        # Don't strip - preserve the exact text including internal spacing
        text_to_send = self._pending_text
        self._pending_text = ""
        
        if text_to_send.strip() and not self._is_duplicate(text_to_send):
            self._mark_sent(text_to_send)
            return text_to_send
        
        return None
    
    def reset(self) -> None:
        """Reset the buffer state."""
        self._segments = []
        self._pending_text = ""
        self._last_processed_index = 0
        self._last_send_time = 0
        # Don't clear _sent_hashes - we want to persist deduplication across sessions
    
    def get_pending_length(self) -> int:
        """Get the length of pending text."""
        return len(self._pending_text)
    
    def get_stats(self) -> dict:
        """Get buffer statistics for debugging."""
        return {
            "pending_length": len(self._pending_text),
            "segments_count": len(self._segments),
            "last_send_time": self._last_send_time,
            "dedup_cache_size": len(self._sent_hashes)
        }


class DirectAudioPlayer:
    """Optimized direct audio player with memory pooling and async playback.
    
    Uses sounddevice for direct audio streaming without file I/O or subprocess calls.
    """
    
    def __init__(self):
        self._audio_thread = None
        self._playing = False
        self._lock = threading.Lock()
        self._playback_executor = None
        self._pre_allocated_buffer = None
        self._sounddevice_available = None  # Will be checked on first use
        
    async def initialize(self):
        """Initialize audio player with pre-allocated resources."""
        # Pre-allocate buffer to reduce memory allocations during playback
        self._pre_allocated_buffer = bytearray(AUDIO_BUFFER_SIZE)
        
        # Create thread pool for audio playback
        from concurrent.futures import ThreadPoolExecutor
        self._playback_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="audio_playback")
        
        # Check sounddevice availability (run in executor to avoid blocking)
        await self._check_sounddevice()
        
    async def _check_sounddevice(self):
        """Check if sounddevice is available (async with executor)."""
        try:
            import sounddevice as sd
            # Use executor for non-blocking device query
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                self._playback_executor,
                sd.query_devices
            )
            self._sounddevice_available = True
            log_print("✅ sounddevice available - using direct audio streaming", SUCCESS)
        except (ImportError, Exception) as e:
            self._sounddevice_available = False
            log_print(f"⚠️  sounddevice not available: {e}", WARNING)
        
    async def shutdown(self):
        """Clean up resources."""
        if self._playback_executor:
            self._playback_executor.shutdown(wait=False)
            self._playback_executor = None
        self._pre_allocated_buffer = None
        
    async def play_audio(self, audio_data: np.ndarray, sample_rate: int):
        """Play audio directly using sounddevice without file I/O.
        
        All I/O operations are run in a thread executor to avoid blocking the event loop.
        
        Args:
            audio_data: numpy array of audio samples (int16)
            sample_rate: sample rate of the audio
        """
        # Try sounddevice first
        if self._sounddevice_available or (self._sounddevice_available is None and ENABLE_DIRECT_STREAMING):
            try:
                import sounddevice as sd
                # Always use executor for non-blocking playback (never block event loop)
                if self._playback_executor:
                    loop = asyncio.get_event_loop()
                    await loop.run_in_executor(
                        self._playback_executor,
                        lambda: sd.play(audio_data, sample_rate, blocking=True)
                    )
                else:
                    # Fallback: create executor if not available
                    from concurrent.futures import ThreadPoolExecutor
                    with ThreadPoolExecutor(max_workers=1) as executor:
                        loop = asyncio.get_event_loop()
                        await loop.run_in_executor(
                            executor,
                            lambda: sd.play(audio_data, sample_rate, blocking=True)
                        )
                return
            except Exception as e:
                log_print(f"⚠️  sounddevice playback error: {e}", WARNING)
        
        # If sounddevice is not available, log a warning
        # We no longer fall back to file-based playback
        log_print("❌ No direct audio playback method available. Install sounddevice or check audio permissions.", ERROR)
        
    async def stream_audio_chunk(self, audio_data: np.ndarray, sample_rate: int):
        """Stream an audio chunk directly to the audio device.
        
        This method is designed for streaming audio playback where chunks
        are played as they arrive, enabling true real-time audio streaming.
        All I/O operations are run in a thread executor.
        
        Args:
            audio_data: numpy array of audio samples (int16)
            sample_rate: sample rate of the audio
        """
        await self.play_audio(audio_data, sample_rate)


class CosyVoiceTTSService(FrameProcessor):
    def __init__(self, api_url="http://localhost:9001/v1/audio/speech", **kwargs):
        super().__init__(**kwargs)
        
        self.api_url = api_url
        log_print(f"✅ TTS Client Configured: {self.api_url}", SUCCESS)
        
        # Detect if we are using the slow F5 engine (Port 9002)
        # We can just check the string, or pass an explicit flag.
        # Checking the URL is the simplest dynamic way.
        self.is_f5 = ":9002" in self.api_url
        if self.is_f5:
            log_print("⚠️  F5-TTS Mode Detected: Timeout extended to 300s.", WARNING)
        
        # Initialize intelligent buffer manager with optimized settings
        self._buffer_manager = TextBufferManager(
            max_buffer_size=MAX_BUFFER_SIZE,
            min_buffer_size=MIN_BUFFER_SIZE_FOR_TIMEOUT,
            timeout_seconds=BUFFER_TIMEOUT_SECONDS
        )
        self._current_task: Optional[asyncio.Task] = None
        self._timeout_task: Optional[asyncio.Task] = None
        self._timeout_event: asyncio.Event = asyncio.Event()
        self.session = None
        
        # Initialize direct audio player
        self._audio_player = DirectAudioPlayer()
        
        # Add circuit breaker for resilience
        self._failure_count = 0
        self._max_failures = 3
        self._circuit_open = False
        self._last_failure_time = 0
        self._circuit_timeout = 30  # 30 seconds
        
        # Add bulkhead for resource isolation
        self._semaphore = asyncio.Semaphore(3)  # Limit concurrent TTS requests
        
        # Add streaming support
        self._streaming_enabled = True
        self._streaming_queue = asyncio.Queue()
        
    async def start(self, frame: StartFrame):
        # Create session with connection pooling for better performance
        connector = aiohttp.TCPConnector(
            limit=10,  # Connection pool size
            limit_per_host=5,
            enable_cleanup_closed=True,
            force_close=False,
        )
        timeout = aiohttp.ClientTimeout(total=300, connect=10)
        self.session = aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            headers={"Connection": "keep-alive"}
        )
        self._timeout_event = asyncio.Event()
        
        # Initialize audio player
        await self._audio_player.initialize()
        
        # Start the timeout monitor task
        self._timeout_task = asyncio.create_task(self._timeout_monitor())
        
        # Perform health check to verify server connectivity
        await self._health_check()
        
        # Start streaming task if enabled
        if self._streaming_enabled:
            self._streaming_task = asyncio.create_task(self._streaming_worker())

    async def stop(self):
        # Cancel timeout monitor
        if self._timeout_task:
            self._timeout_task.cancel()
            try:
                await asyncio.wait_for(self._timeout_task, timeout=1.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        
        # Cancel streaming task
        if hasattr(self, '_streaming_task') and self._streaming_task:
            self._streaming_task.cancel()
            try:
                await asyncio.wait_for(self._streaming_task, timeout=1.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        
        # Cancel any pending generation
        if self._current_task:
            self._current_task.cancel()
            try:
                await asyncio.wait_for(self._current_task, timeout=1.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        
        # Shutdown audio player
        await self._audio_player.shutdown()
        
        # Close session with timeout
        if self.session:
            await asyncio.wait_for(self.session.close(), timeout=2.0)
        
        # Flush any remaining text
        final_text = self._buffer_manager.flush_remaining()
        if final_text:
            log_print(f"📝 Flushing final text: '{final_text[:50]}...' " if len(final_text) > 50 else f"📝 Flushing final text: '{final_text}'", INFO)

    async def _timeout_monitor(self):
        """Background task that periodically checks for buffer timeouts."""
        try:
            while True:
                await asyncio.wait_for(
                    self._timeout_event.wait(), 
                    timeout=0.1  # Check every 100ms for better responsiveness
                )
                self._timeout_event.clear()
        except asyncio.TimeoutError:
            # Check if we should flush on timeout
            pass
        except asyncio.CancelledError:
            return
    
    async def _check_and_flush_timeout(self, direction):
        """Check for timeout flush opportunity.
        
        DISABLED: TTS now only flushes on LLMFullResponseEndFrame to ensure
        complete sentences are synthesized together. This prevents fragmented
        audio output when LLM is still streaming tokens.
        """
        pass  # No-op: TTS only sends on LLM end frame
    
    async def _health_check(self):
        """Verify TTS server is reachable and healthy before first use."""
        try:
            # Extract base URL for health endpoint
            base_url = self.api_url.replace('/v1/audio/speech', '')
            health_url = f"{base_url}/health"
            
            async with self.session.get(health_url) as resp:  # type: ignore
                if resp.status == 200:
                    data = await resp.json()
                    status = data.get('status', 'unknown')
                    if status == 'healthy':
                        log_print(f"✅ TTS Server healthy: {health_url}", SUCCESS)
                        # Reset circuit breaker on successful health check
                        self._circuit_open = False
                        self._failure_count = 0
                    else:
                        log_print(f"⚠️  TTS Server status: {status}", WARNING)
                else:
                    log_print(f"⚠️  TTS Server health check failed: HTTP {resp.status}", WARNING)
        except Exception as e:
            log_print(f"⚠️  Could not connect to TTS server: {e}", WARNING)
            log_print(f"   (Is the TTS container running? 'docker compose up tts-cosyvoice')", INFO)
    
    def _is_valid_tts_text(self, text: str) -> bool:
        """
        Check if text is valid for TTS processing.
        Filters out empty, very short, or meaningless text.
        """
        if not text:
            return False
        
        stripped = text.strip()
        
        # Filter out empty or whitespace-only text
        if not stripped:
            return False
        
        # Filter out single punctuation marks (but allow words with punctuation)
        if stripped in {'.', '!', '?', ',', ';', ':', '-', '...', '…'}:
            return False
        
        # Count alphanumeric characters (excluding punctuation)
        meaningful_chars = len([c for c in stripped if c.isalnum()])
        
        # Count alpha characters (letters only)
        alpha_chars = len([c for c in stripped if c.isalpha()])
        
        # Count digits
        digit_chars = len([c for c in stripped if c.isdigit()])
        
        # Must have at least one letter OR at least one digit
        if alpha_chars == 0 and digit_chars == 0:
            return False
        
        # Must have at least 2 meaningful characters (to filter out single letters like "I", "A")
        # but allow short words like "Hi", "OK", "No" or numbers like "42"
        # EXCEPTION: Allow single digits to pass through so they can be combined into numbers
        if meaningful_chars < 2 and not text.strip().isdigit():
            return False
        
        return True
    
    async def _generate_audio(self, text: str, direction):
        # Check circuit breaker
        if self._circuit_open:
            current_time = time.time()
            if current_time - self._last_failure_time > self._circuit_timeout:
                # Try to close circuit
                log_print("🔄 Circuit breaker timeout, attempting to close circuit", INFO)
                self._circuit_open = False
                self._failure_count = 0
            else:
                log_print("⚠️  Circuit breaker is OPEN, skipping TTS request", WARNING)
                return
        
        # Use bulkhead to limit concurrent requests
        async with self._semaphore:
            if not self.session:
                self.session = aiohttp.ClientSession()
            
            # Validate text before processing
            if not self._is_valid_tts_text(text):
                log_print(f"⏭️  Skipping invalid/short text for TTS: '{text[:30]}...' " if len(text) > 30 else f"⏭️  Skipping invalid/short text for TTS: '{text}'", INFO)
                return
            
            log_print(f"🔊 Sending to {self.api_url}: '{text[:80]}...' " if len(text) > 200 else f"🔊 Sending to {self.api_url}: '{text}'", INFO)
            await self.push_frame(TTSStartedFrame(), direction)
            
            try:
                # Use WebSocket streaming if enabled, otherwise fall back to HTTP POST
                if TTS_USE_WEBSOCKET:
                    await self._generate_audio_websocket(text, direction)
                else:
                    await self._generate_audio_http(text, direction)
                
                # Reset failure count on success
                self._failure_count = 0
            except Exception as e:
                # Increment failure count
                self._failure_count += 1
                log_print(f"❌ TTS Error: {e}", ERROR)
                
                # Open circuit breaker if too many failures
                if self._failure_count >= self._max_failures:
                    self._circuit_open = True
                    self._last_failure_time = time.time()
                    log_print(f"⚠️  Circuit breaker OPENED after {self._failure_count} failures", WARNING)
            
            await self.push_frame(TTSStoppedFrame(), direction)
    
    async def _generate_audio_http(self, text: str, direction):
        """Generate audio using HTTP POST with streaming support."""
        # --- DYNAMIC TIMEOUT LOGIC ---
        # F5 (CPU) needs 5 minutes. Others use TTS_TIMEOUT from env (default 30s).
        timeout_seconds = 300 if self.is_f5 else TTS_TIMEOUT
        timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        
        audio_buffer = bytearray()
        header_parsed = False
        wav_header_size = 44  # Standard WAV header size
        
        try:
            async with self.session.post(  # type: ignore
                self.api_url, 
                json={"text": text, "speaker_id": "univox"},
                timeout=timeout 
            ) as response:
                
                if response.status != 200:
                    log_print(f"❌ TTS Server Error: {response.status}", ERROR)
                    # Print body for debugging errors
                    try:
                        err_text = await response.text()
                        log_print(f"   Details: {err_text}", DEBUG)
                    except: pass
                    return
                
                # Stream audio chunks as they arrive for lower latency
                async for chunk in response.content.iter_chunked(4096):
                    if chunk:
                        audio_buffer.extend(chunk)
                        
                        # Parse WAV header from first chunk
                        if not header_parsed and len(audio_buffer) >= wav_header_size:
                            if audio_buffer[:4] == b'RIFF':
                                header_parsed = True
                                # Extract audio data after header
                                audio_data_bytes = audio_buffer[wav_header_size:]
                                
                                # Play first chunk immediately if we have enough data
                                if len(audio_data_bytes) >= 4096:
                                    audio_data = np.frombuffer(audio_data_bytes, dtype=np.int16)
                                    if len(audio_data) > 0:
                                        await self._audio_player.play_audio(audio_data, 22050)
                                        audio_buffer = bytearray()  # Clear buffer after playing
                            else:
                                # Raw audio without WAV header
                                if len(audio_buffer) >= 4096:
                                    audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                                    if len(audio_data) > 0:
                                        await self._audio_player.play_audio(audio_data, 22050)
                                        audio_buffer = bytearray()
                        
                        # For subsequent chunks, play when we have enough data
                        elif header_parsed and len(audio_buffer) >= 4096:
                            audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                            if len(audio_data) > 0:
                                await self._audio_player.play_audio(audio_data, 22050)
                                audio_buffer = bytearray()  # Clear buffer after playing
                
                # Play any remaining audio in buffer
                if len(audio_buffer) > 0:
                    if header_parsed and len(audio_buffer) > wav_header_size:
                        audio_data = np.frombuffer(audio_buffer[wav_header_size:], dtype=np.int16)
                    else:
                        audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                    
                    if len(audio_data) > 0:
                        await self._audio_player.play_audio(audio_data, 22050)
                
                if self.is_f5:
                    log_print(f"✅ F5 Audio streaming completed", SUCCESS)
        
        except asyncio.TimeoutError:
            log_print(f"❌ TTS Timeout: Server took longer than {timeout_seconds}s.", ERROR)
        except Exception as e:
            log_print(f"❌ TTS Client Error: {e}", ERROR)
    
    async def _generate_audio_websocket(self, text: str, direction):
        """Optimized WebSocket streaming with true real-time chunked playback."""
        ws_url = self.api_url.replace('http://', 'ws://').replace('https://', 'wss://')
        ws_url = ws_url.replace('/v1/audio/speech', '/v1/audio/speech/stream')
        
        timeout_seconds = 300 if self.is_f5 else TTS_TIMEOUT
        audio_buffer = bytearray()
        header_parsed = False
        wav_header_size = 44  # Standard WAV header size
        first_chunk_played = False
        
        try:
            async with websockets.connect(
                ws_url, 
                ping_timeout=timeout_seconds,
                ping_interval=20,
                compression=None  # Disable compression for speed
            ) as websocket:
                await websocket.send(json.dumps({"text": text}))
                
                # Process chunks as they arrive for real-time playback
                while True:
                    try:
                        message = await asyncio.wait_for(websocket.recv(), timeout=10)
                        
                        if isinstance(message, str):
                            data = json.loads(message)
                            if data.get("done"):
                                # Play any remaining audio in buffer
                                if len(audio_buffer) > wav_header_size:
                                    remaining_audio = audio_buffer[wav_header_size:] if not header_parsed else audio_buffer
                                    if len(remaining_audio) >= 2048:  # Minimum chunk size to play
                                        audio_data = np.frombuffer(remaining_audio, dtype=np.int16)
                                        if len(audio_data) > 0:
                                            await self._audio_player.play_audio(audio_data, 22050)
                                break
                            elif data.get("error"):
                                log_print(f"❌ WebSocket Error: {data['error']}", ERROR)
                                return
                        else:
                            # Accumulate audio data
                            audio_buffer.extend(message)
                            
                            # Parse WAV header from first chunk
                            if not header_parsed and len(audio_buffer) >= wav_header_size:
                                if audio_buffer[:4] == b'RIFF':
                                    header_parsed = True
                                    # Extract audio data after header
                                    audio_data_bytes = audio_buffer[wav_header_size:]
                                    
                                    # Play first chunk immediately if we have enough data
                                    if len(audio_data_bytes) >= 4096:  # Playable chunk size
                                        audio_data = np.frombuffer(audio_data_bytes, dtype=np.int16)
                                        if len(audio_data) > 0:
                                            await self._audio_player.play_audio(audio_data, 22050)
                                            first_chunk_played = True
                                            audio_buffer = bytearray()  # Clear buffer after playing
                                else:
                                    # Raw audio without WAV header
                                    if len(audio_buffer) >= 4096:
                                        audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                                        if len(audio_data) > 0:
                                            await self._audio_player.play_audio(audio_data, 22050)
                                            first_chunk_played = True
                                            audio_buffer = bytearray()
                            
                            # For subsequent chunks, play when we have enough data
                            elif header_parsed and len(audio_buffer) >= 4096:
                                audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                                if len(audio_data) > 0:
                                    await self._audio_player.play_audio(audio_data, 22050)
                                    audio_buffer = bytearray()  # Clear buffer after playing
                            
                    except asyncio.TimeoutError:
                        break
                
                # Play any remaining audio in buffer
                if len(audio_buffer) > 0:
                    audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                    if len(audio_data) > 0:
                        await self._audio_player.play_audio(audio_data, 22050)
                    
        except (ConnectionRefusedError, OSError):
            await self._generate_audio_http(text, direction)
        except Exception:
            await self._generate_audio_http(text, direction)
    
    async def _streaming_worker(self):
        """Worker task for streaming audio chunks in real-time."""
        try:
            while True:
                chunk = await self._streaming_queue.get()
                if chunk is None:
                    break
                
                # Process audio chunk immediately
                try:
                    audio_data = np.frombuffer(chunk, dtype=np.int16)
                    if len(audio_data) > 0:
                        # Play small chunks immediately for real-time feel
                        if len(audio_data) <= 4096:  # Small chunks
                            await self._audio_player.play_audio(audio_data, 22000)
                except Exception as e:
                    log_print(f"⚠️  Streaming chunk error: {e}")
                    
        except asyncio.CancelledError:
            return
        except Exception as e:
            log_print(f"❌ Streaming worker error: {e}", ERROR)
    
    async def _handle_conversation_reset(self, direction):
        """Handle conversation reset by clearing buffers and cancelling pending tasks."""
        log_print("🔄 TTS: Handling conversation reset", INFO)
        
        # Cancel any pending TTS generation
        if self._current_task and not self._current_task.done():
            self._current_task.cancel()
            try:
                await asyncio.wait_for(self._current_task, timeout=1.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            log_print("🔄 TTS: Cancelled pending generation task", INFO)
        
        # Reset the buffer manager
        self._buffer_manager.reset()
        log_print("🔄 TTS: Buffer manager reset", INFO)
        
        # Ensure lock file is cleaned up
        lock_file = "speaking.lock"
        if os.path.exists(lock_file):
            try:
                os.remove(lock_file)
                log_print("🔄 TTS: Cleaned up speaking.lock", INFO)
            except Exception as e:
                log_print(f"⚠️  TTS: Failed to cleanup speaking.lock: {e}", WARNING)
        
        # Clear streaming queue
        while not self._streaming_queue.empty():
            try:
                self._streaming_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
    
    async def process_frame(self, frame: Frame, direction):
        if isinstance(frame, StartFrame):
            await self.start(frame)
            await super().process_frame(frame, direction)
            return
        
        # Handle conversation reset frame
        if isinstance(frame, ConversationResetFrame):
            await self._handle_conversation_reset(direction)
            await super().process_frame(frame, direction)
            return
        
        if isinstance(frame, TextFrame):
            text = frame.text
            
            # DEBUG: Log every TextFrame received by TTS
            log_print(f"🔤 TTS Received TextFrame: '{text}'", DEBUG)
            
            # Accept ALL text from LLM - remove strict validation to preserve complete responses
            # The LLM should be trusted to provide valid text
            # Only filter out completely empty/None text
            if not text:
                log_print(f"⚠️  TTS TextFrame REJECTED - empty text", WARNING)
                return
            
            # Add text to buffer - DO NOT send TTS yet
            # TTS will only be sent when LLM sends LLMFullResponseEndFrame
            self._buffer_manager.add_text(text)
            
            # Note: We no longer check for timeout flush or send on sentence boundaries
            # This ensures TTS only processes complete LLM responses
            return
        
        if isinstance(frame, LLMFullResponseEndFrame):
            log_print("📋 LLM Response End Frame received - flushing remaining TTS buffer", INFO)
            # Cancel timeout task first
            if self._timeout_task:
                self._timeout_task.cancel()
                try:
                    await self._timeout_task
                except asyncio.CancelledError:
                    pass
            
            # Flush any remaining text
            final_text = self._buffer_manager.flush_remaining()
            if final_text and self._is_valid_tts_text(final_text):
                log_print(f"🗣️  TTS Final flush ({len(final_text)} chars): '{final_text[:60]}...'" if len(final_text) > 60 else f"🗣️  TTS Final flush: '{final_text}'", INFO)
                await self._generate_audio(final_text, direction)
            
            # Reset buffer for next conversation
            self._buffer_manager.reset()
            
            # Restart timeout monitor
            self._timeout_event = asyncio.Event()
            self._timeout_task = asyncio.create_task(self._timeout_monitor())
            
            await super().process_frame(frame, direction)
            return
        
        await super().process_frame(frame, direction)