import os
import io
import asyncio
import aiohttp
import websockets
import json
import re
import time
import hashlib
import wave
import numpy as np
import wave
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

# Import resilience patterns
from ..resilience.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError, CircuitBreakerConfig
from ..resilience.bulkhead import Bulkhead, BulkheadFullError, BulkheadConfig

# Load TTS timeout from environment (default: 60s, F5: 300s)
TTS_TIMEOUT = int(os.getenv("TTS_TIMEOUT", "60"))

# Enable WebSocket streaming for TTS (set to false to use HTTP POST)
TTS_USE_WEBSOCKET = os.getenv("TTS_USE_WEBSOCKET", "true").lower() == "true"

# Debug: Write received audio to file for debugging
TTS_CLIENT_DEBUG_WRITE_AUDIO = os.getenv("TTS_CLIENT_DEBUG_WRITE_AUDIO", "false").lower() == "true"

# Optimized buffer settings for low-latency streaming
# These values are tuned for responsive speech synthesis
MAX_BUFFER_SIZE = int(os.getenv("TTS_MAX_BUFFER_SIZE", "100"))  # Reduced from 150 for faster initial synthesis
BUFFER_TIMEOUT_SECONDS = float(os.getenv("TTS_BUFFER_TIMEOUT", "0.3"))  # Reduced from 0.5s for lower latency
MIN_BUFFER_SIZE_FOR_TIMEOUT = int(os.getenv("TTS_MIN_BUFFER_SIZE", "20"))  # Lower threshold for faster flushing

# Streaming chunk size for real-time audio delivery
STREAMING_CHUNK_SIZE = int(os.getenv("TTS_STREAMING_CHUNK_SIZE", "2048"))

# Enable direct audio streaming (bypass file I/O)
ENABLE_DIRECT_STREAMING = os.getenv("TTS_DIRECT_STREAMING", "true").lower() == "true"

# Pre-allocated audio buffer size to reduce memory allocations
AUDIO_BUFFER_SIZE = int(os.getenv("TTS_AUDIO_BUFFER_SIZE", "65536"))  # 64KB pre-allocated buffer

# Thread pool settings
TTS_PLAYBACK_WORKERS = int(os.getenv("TTS_PLAYBACK_WORKERS", "2"))
TTS_CHUNK_WORKERS = int(os.getenv("TTS_CHUNK_WORKERS", "1"))

# Connection pool settings
TTS_CONNECTION_LIMIT_PER_HOST = int(os.getenv("TTS_CONNECTION_LIMIT_PER_HOST", "5"))
TTS_DRAIN_TIMEOUT = float(os.getenv("TTS_DRAIN_TIMEOUT", "0.5"))

# Resilience settings
TTS_FAILURE_THRESHOLD = int(os.getenv("TTS_FAILURE_THRESHOLD", "3"))
TTS_RECOVERY_TIMEOUT = float(os.getenv("TTS_RECOVERY_TIMEOUT", "30"))
TTS_MAX_CONCURRENT = int(os.getenv("TTS_MAX_CONCURRENT", "3"))
TTS_MAX_QUEUE = int(os.getenv("TTS_MAX_QUEUE", "10"))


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
        self._pending_text: str = ""
        self._first_text_time: float = 0  # Track when text was first added for timeout
        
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
        Add text to buffer for streaming TTS synthesis.
        
        Optimized for low-latency streaming:
        - Tracks first text time for timeout detection
        - Checks for sentence boundaries for early flush opportunities
        - Prevents duplicates
        
        Args:
            text: Text to add to buffer
        """
        if not text:
            return
        
        # Track when text was first added (for timeout)
        if not self._pending_text:
            self._first_text_time = time.time()
        
        # Add text to buffer - preserve spaces between words
        self._pending_text += text
        
        # Check for duplicates
        if self._is_duplicate(self._pending_text.strip()):
            # Clear pending if it's a duplicate
            self._pending_text = ""
            self._first_text_time = 0
            return
    
    def should_flush_on_timeout(self) -> Optional[str]:
        """
        Check if we should flush the buffer due to timeout.
        
        Uses _first_text_time to correctly calculate time since text was added,
        not since last flush.
        
        Returns text to send or None.
        """
        if not self._pending_text or len(self._pending_text) < self.min_buffer_size:
            return None
        
        # Calculate time since text was first added
        time_since_first = time.time() - self._first_text_time if self._first_text_time else 0
        
        # Flush if timeout has passed
        if time_since_first >= self.timeout_seconds:
            text_to_send = self._pending_text.strip()
            if text_to_send and not self._is_duplicate(text_to_send):
                self._mark_sent(text_to_send)
                self._pending_text = ""
                self._first_text_time = 0
                return text_to_send
            else:
                self._pending_text = ""
                self._first_text_time = 0
        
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
        self._first_text_time = 0
        self._last_processed_index = 0
        # Don't clear _sent_hashes - we want to persist deduplication across sessions
    
    def get_pending_length(self) -> int:
        """Get the length of pending text."""
        return len(self._pending_text)
    
    def get_stats(self) -> dict:
        """Get buffer statistics for debugging."""
        return {
            "pending_length": len(self._pending_text),
            "segments_count": len(self._segments),
            "first_text_time": self._first_text_time,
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
        self._playback_executor = ThreadPoolExecutor(max_workers=TTS_PLAYBACK_WORKERS, thread_name_prefix="audio_playback")
        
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
                log_print(f"🔊 Playing audio: {len(audio_data)} samples at {sample_rate}Hz", DEBUG)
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
                    with ThreadPoolExecutor(max_workers=TTS_CHUNK_WORKERS) as executor:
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
    def __init__(
        self, 
        api_url="http://localhost:9001/v1/audio/speech", 
        speaking_state: Optional[dict] = None,
        **kwargs
    ):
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
        
        # Add circuit breaker for resilience (from src/resilience/)
        self._circuit_breaker = CircuitBreaker(
            "tts_cosyvoice",
            failure_threshold=TTS_FAILURE_THRESHOLD,
            recovery_timeout=TTS_RECOVERY_TIMEOUT
        )
        
        # Add bulkhead for resource isolation (from src/resilience/)
        self._bulkhead = Bulkhead(
            "tts_cosyvoice",
            max_concurrent=TTS_MAX_CONCURRENT,
            max_queue=TTS_MAX_QUEUE
        )
        
        # Add streaming support
        self._streaming_enabled = True
        self._streaming_queue = asyncio.Queue()
        
        # Shared speaking state for VAD suppression (in-memory lock)
        # This allows TTS to signal STT not to process microphone input
        self._speaking_state = speaking_state if speaking_state is not None else {}
        self._speaking_lock = asyncio.Lock()
        
    async def start(self, frame: StartFrame):
        # Create session with connection pooling for better performance
        connector = aiohttp.TCPConnector(
            limit=10,  # Connection pool size
            limit_per_host=TTS_CONNECTION_LIMIT_PER_HOST,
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
        log_print(f"🎵 _generate_audio called with text: {text[:200]}...", INFO)
        
        async def _do_generate():
            if not self.session:
                self.session = aiohttp.ClientSession()
            
            # Validate text before processing
            if not self._is_valid_tts_text(text):
                log_print(f"⏭️  Skipping invalid/short text for TTS: '{text[:30]}...' " if len(text) > 30 else f"⏭️  Skipping invalid/short text for TTS: '{text}'", INFO)
                return
            
            url_to_use = self.api_url.replace("/v1/audio/speech", "/v1/audio/speech/stream") if TTS_USE_WEBSOCKET else self.api_url
            log_print(f"🔊 Sending to {url_to_use}: '{text[:80]}...' " if len(text) > 200 else f"🔊 Sending to {url_to_use}: '{text}'", INFO)
            await self.push_frame(TTSStartedFrame(), direction)
            
            # Set speaking state (tells STT to suppress VAD)
            async with self._speaking_lock:
                self._speaking_state["is_speaking"] = True
            
            # Use WebSocket streaming if enabled, otherwise fall back to HTTP POST (with circuit breaker)
            log_print(f"🔌 Checking if Websocket is available: TTS_USE_WEBSOCKET={TTS_USE_WEBSOCKET}", INFO)
            if TTS_USE_WEBSOCKET:
                await self._circuit_breaker.call(self._generate_audio_websocket, text, direction)
                log_print(f"🔌 Received audio from WEBSOCKET", DEBUG)
            else:
                await self._circuit_breaker.call(self._generate_audio_http, text, direction)
                log_print(f"🔌 Received audio from HTTP", DEBUG)
            
            # Clear speaking state (allows STT to resume VAD)
            async with self._speaking_lock:
                self._speaking_state["is_speaking"] = False
            
            await self.push_frame(TTSStoppedFrame(), direction)
        
        # Use bulkhead to limit concurrent requests (from src/resilience/)
        try:
            await self._bulkhead.execute(_do_generate())
        except BulkheadFullError:
            log_print("⚠️  Bulkhead queue full, skipping TTS request", WARNING)
    
    def is_speaking(self) -> bool:
        """Check if TTS is currently speaking (for VAD suppression)."""
        return self._speaking_state.get("is_speaking", False)
    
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
                                        log_print(f"🔊 Playing audio: {len(audio_data)} samples", DEBUG)
                                        await self._audio_player.play_audio(audio_data, 22050)
                                        audio_buffer = bytearray()  # Clear buffer after playing
                            else:
                                # Raw audio without WAV header
                                if len(audio_buffer) >= 4096:
                                    audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                                    if len(audio_data) > 0:
                                        log_print(f"🔊 Playing audio: {len(audio_data)} samples", DEBUG)
                                        await self._audio_player.play_audio(audio_data, 22050)
                                        audio_buffer = bytearray()
                        
                        # For subsequent chunks, play when we have enough data
                        elif header_parsed and len(audio_buffer) >= 4096:
                            audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                            if len(audio_data) > 0:
                                log_print(f"🔊 Playing audio: {len(audio_data)} samples", DEBUG)
                                await self._audio_player.play_audio(audio_data, 22050)
                                audio_buffer = bytearray()  # Clear buffer after playing
                
                # Play any remaining audio in buffer
                if len(audio_buffer) > 0:
                    if header_parsed and len(audio_buffer) > wav_header_size:
                        audio_data = np.frombuffer(audio_buffer[wav_header_size:], dtype=np.int16)
                    else:
                        audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                    
                    if len(audio_data) > 0:
                        log_print(f"🔊 Playing audio: {len(audio_data)} samples", DEBUG)
                        await self._audio_player.play_audio(audio_data, 22050)
                
                if self.is_f5:
                    log_print(f"✅ F5 Audio streaming completed", SUCCESS)
        
        except asyncio.TimeoutError:
            log_print(f"❌ TTS Timeout: Server took longer than {timeout_seconds}s.", ERROR)
        except websockets.exceptions.ConnectionClosedError as e:
            # WebSocket closed without proper close frame - this is common with TTS servers
            # Audio was likely received successfully, just a clean shutdown issue
            log_print(f"⚠️  WebSocket closed without close frame (code={e.code}): {e.reason}", WARNING)
        except Exception as e:
            log_print(f"❌ TTS Client Error: {e}", ERROR)
    
    async def _generate_audio_websocket(self, text: str, direction):
        """
        Optimized WebSocket TTS streaming with real-time playback and comprehensive debugging.
        
        Features:
        - Streams raw PCM audio from server (16-bit, 22050Hz, mono)
        - Real-time playback with configurable buffer sizes
        - Complete audio accumulation for debugging
        - Graceful fallback to HTTP on errors
        - Detailed logging at INFO and DEBUG levels
        """
        
        # Configuration
        timeout_seconds = 300 if self.is_f5 else TTS_TIMEOUT
        playback_buffer_size = 16384  # 16KB = ~0.37s at 22,050Hz, 16-bit mono
        sample_rate = 22050
        
        # Buffers
        audio_buffer = bytearray()           # For real-time playback (cleared after playing)
        complete_audio_buffer = bytearray()  # For complete audio (never cleared)
        
        # State tracking
        received_done_message = False
        debug_file_written = False
        session_start_time = time.time()
        chunk_count = 0
        total_audio_bytes = 0
        first_chunk_played = False
        
        log_print(f"🎤 Starting WebSocket TTS for: '{text[:50]}...'" if len(text) > 50 else f"🎤 Starting WebSocket TTS for: '{text}'", INFO)
        log_print(f"📊 Text length: {len(text)} characters", DEBUG)
        
        try:
            # Build WebSocket URL
            ws_url = self.api_url.replace('http://', 'ws://').replace('https://', 'wss://')
            ws_url = ws_url.replace('/v1/audio/speech', '/v1/audio/speech/stream')
            log_print(f"🔗 WebSocket URL: {ws_url}", DEBUG)
            
            log_print(f"🔌 Connecting to WebSocket...", INFO)
            async with websockets.connect(
                ws_url, 
                ping_timeout=timeout_seconds,
                ping_interval=None,
                compression=None
            ) as websocket:
                log_print(f"✅ WebSocket connected", INFO)
                
                # Send TTS request
                await websocket.send(json.dumps({"text": text}))
                log_print(f"📤 TTS request sent", INFO)
                
                # Configure timeouts
                recv_timeout = timeout_seconds
                consecutive_timeouts = 0
                max_consecutive_timeouts = 3
                
                log_print(f"🎧 Starting audio reception (buffer size: {playback_buffer_size} bytes)...", DEBUG)
                
                while True:
                    try:
                        # Receive message
                        message = await asyncio.wait_for(websocket.recv(), timeout=recv_timeout)
                        consecutive_timeouts = 0
                        recv_timeout = 10  # Shorter after first message
                        chunk_count += 1
                        
                        log_print(f"📥 Received chunk #{chunk_count}: {len(message)} bytes", DEBUG)
                        
                        # Handle JSON messages
                        if isinstance(message, str):
                            try:
                                data = json.loads(message)
                                log_print(f"📄 JSON message: {data}", DEBUG)
                                
                                if data.get("done"):
                                    received_done_message = True
                                    
                                    # Extract metrics
                                    duration = data.get("duration_sec", 0)
                                    inference_time = data.get("inference_time_sec", 0)
                                    rtf = data.get("rtf", 0)
                                    total_chunks = data.get("total_chunks", 0)
                                    
                                    log_print(f"✅ Received 'done' signal from server", INFO)
                                    log_print(f"📊 Server metrics:", INFO)
                                    log_print(f"  • Audio duration: {duration:.2f}s", INFO)
                                    log_print(f"  • Inference time: {inference_time:.2f}s", INFO)
                                    log_print(f"  • Real-time factor: {rtf:.2f}", INFO)
                                    log_print(f"  • Total chunks: {total_chunks}", INFO)
                                    
                                    # Try to receive any remaining audio
                                    drain_count = 0
                                    try:
                                        log_print(f"🔍 Draining remaining audio...", DEBUG)
                                        while True:
                                            extra = await asyncio.wait_for(websocket.recv(), timeout=TTS_DRAIN_TIMEOUT)
                                            drain_count += 1
                                            if isinstance(extra, (bytes, bytearray)):
                                                log_print(f"📥 Drain #{drain_count}: {len(extra)} bytes", DEBUG)
                                                audio_buffer.extend(extra)
                                                complete_audio_buffer.extend(extra)
                                                total_audio_bytes += len(extra)
                                            else:
                                                log_print(f"📥 Drain message #{drain_count}: {type(extra).__name__}", DEBUG)
                                    except asyncio.TimeoutError:
                                        if drain_count > 0:
                                            log_print(f"⏱️  Drained {drain_count} extra chunks", DEBUG)
                                    
                                    break
                                    
                                elif data.get("error"):
                                    error_msg = data.get("error", "Unknown error")
                                    log_print(f"❌ Server error: {error_msg}", ERROR)
                                    raise Exception(f"Server error: {error_msg}")
                                    
                            except json.JSONDecodeError:
                                log_print(f"⚠️  Invalid JSON: {message[:100]}", WARNING)
                                continue
                        
                        # Handle binary audio data (raw PCM from server)
                        else:
                            total_audio_bytes += len(message)
                            
                            # Add to buffers
                            audio_buffer.extend(message)
                            complete_audio_buffer.extend(message)
                            
                            log_print(f"📊 Buffers: playback={len(audio_buffer)} bytes, complete={len(complete_audio_buffer)} bytes", DEBUG)
                            
                            # Play audio when we have enough data
                            if len(audio_buffer) >= playback_buffer_size:
                                # Ensure byte alignment for 16-bit audio
                                if len(audio_buffer) % 2 != 0:
                                    log_print(f"🔧 Trimming 1 byte for alignment", DEBUG)
                                    audio_buffer = audio_buffer[:-1]
                                
                                # Convert to numpy array and play
                                audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                                
                                if len(audio_data) > 0:
                                    duration = len(audio_data) / sample_rate
                                    
                                    # Log first playback
                                    if not first_chunk_played:
                                        log_print(f"▶️  Starting audio playback at {sample_rate}Hz", INFO)
                                        first_chunk_played = True
                                        log_print(f"▶️  First chunk: {len(audio_data)} samples ({duration:.2f}s)", DEBUG)
                                    else:
                                        log_print(f"▶️  Playing chunk: {len(audio_data)} samples ({duration:.2f}s)", DEBUG)
                                    
                                    await self._audio_player.play_audio(audio_data, sample_rate)
                                
                                # Clear playback buffer
                                audio_buffer = bytearray()
                                log_print(f"🧹 Cleared playback buffer", DEBUG)
                        
                    except asyncio.TimeoutError:
                        consecutive_timeouts += 1
                        log_print(f"⏳ Timeout #{consecutive_timeouts}/{max_consecutive_timeouts}", WARNING)
                        
                        if consecutive_timeouts >= max_consecutive_timeouts:
                            log_print(f"❌ Max timeouts reached", ERROR)
                            break
                        
                        continue
                
                # Play any remaining audio in buffer (less than playback_buffer_size)
                log_print(f"🔚 Main loop ended, checking remaining audio", DEBUG)
                
                if len(audio_buffer) >= 2:  # Need at least 2 bytes for one 16-bit sample
                    # Ensure byte alignment
                    if len(audio_buffer) % 2 != 0:
                        log_print(f"🔧 Trimming 1 byte from final buffer for alignment", DEBUG)
                        audio_buffer = audio_buffer[:-1]
                    
                    if len(audio_buffer) >= 2:
                        audio_data = np.frombuffer(audio_buffer, dtype=np.int16)
                        
                        if len(audio_data) > 0:
                            duration = len(audio_data) / sample_rate
                            log_print(f"▶️  Playing final audio: {len(audio_data)} samples ({duration:.2f}s)", INFO)
                            await self._audio_player.play_audio(audio_data, sample_rate)
                        else:
                            log_print(f"⚠️  No audio data in final buffer", WARNING)
                    else:
                        log_print(f"⚠️  Final buffer too small ({len(audio_buffer)} bytes)", WARNING)
                else:
                    log_print(f"ℹ️  No audio in final buffer", DEBUG)
                
                # Calculate and log client-side statistics
                session_duration = time.time() - session_start_time
                expected_audio_duration = total_audio_bytes / (sample_rate * 2)  # 2 bytes per 16-bit sample
                
                log_print(f"📊 Client statistics:", INFO)
                log_print(f"  • Session duration: {session_duration:.2f}s", INFO)
                log_print(f"  • Audio bytes received: {total_audio_bytes}", INFO)
                log_print(f"  • Expected audio duration: {expected_audio_duration:.2f}s", INFO)
                log_print(f"  • Messages processed: {chunk_count}", INFO)
                log_print(f"  • Complete buffer size: {len(complete_audio_buffer)} bytes", DEBUG)
                
                # Write debug WAV file if enabled
                if TTS_CLIENT_DEBUG_WRITE_AUDIO:
                    if len(complete_audio_buffer) > 0:
                        log_print(f"💾 Writing debug WAV file...", INFO)
                        debug_file_written = await self._write_debug_wav_from_pcm(complete_audio_buffer, sample_rate, received_done_message)
                        
                        if debug_file_written:
                            log_print(f"✅ Debug WAV file written successfully", INFO)
                        else:
                            log_print(f"❌ Debug WAV file writing failed", ERROR)
                    else:
                        log_print(f"⚠️  No audio data to write to debug file", WARNING)
                
                # Log completion status
                if received_done_message:
                    log_print(f"✅ TTS completed successfully via WebSocket", INFO)
                else:
                    log_print(f"⚠️  TTS completed without 'done' message", WARNING)
                    if not debug_file_written and TTS_CLIENT_DEBUG_WRITE_AUDIO:
                        log_print(f"⚠️  Debug WAV file was not written due to missing audio", WARNING)
                
                log_print(f"🎉 WebSocket TTS session complete", INFO)
        
        except (ConnectionRefusedError, OSError) as e:
            log_print(f"❌ WebSocket connection failed: {e}", ERROR)
            session_duration = time.time() - session_start_time
            log_print(f"📊 Connection failed after {session_duration:.1f}s", INFO)
            
            # Save partial audio before falling back
            if TTS_CLIENT_DEBUG_WRITE_AUDIO and len(complete_audio_buffer) > 0:
                log_print(f"💾 Writing partial debug WAV before HTTP fallback", INFO)
                await self._write_debug_wav_from_pcm(complete_audio_buffer, sample_rate, False)
                debug_file_written = True
            elif TTS_CLIENT_DEBUG_WRITE_AUDIO:
                log_print(f"⚠️  No audio to save before HTTP fallback", WARNING)
            
            log_print(f"🔄 Falling back to HTTP TTS", INFO)
            await self._generate_audio_http(text, direction)
        
        except Exception as e:
            log_print(f"❌ Unexpected WebSocket error: {e}", ERROR)
            session_duration = time.time() - session_start_time
            log_print(f"📊 Error occurred after {session_duration:.1f}s", INFO)
            
            # Save debug audio if we have any
            if TTS_CLIENT_DEBUG_WRITE_AUDIO and len(complete_audio_buffer) > 0 and not debug_file_written:
                log_print(f"💾 Writing debug WAV from error state", INFO)
                await self._write_debug_wav_from_pcm(complete_audio_buffer, sample_rate, False)
            elif TTS_CLIENT_DEBUG_WRITE_AUDIO and not debug_file_written:
                log_print(f"⚠️  Debug WAV file was not written - no audio data available", WARNING)
            
            log_print(f"🔄 Falling back to HTTP TTS", INFO)
            await self._generate_audio_http(text, direction)
    
    async def _write_debug_wav_from_pcm(self, pcm_buffer: bytearray, sample_rate: int, received_done: bool) -> bool:
        """
        Write raw PCM data to WAV file for debugging.
        
        Args:
            pcm_buffer: Raw PCM audio data (16-bit, mono)
            sample_rate: Sample rate in Hz
            received_done: Whether the server sent a 'done' message
        
        Returns:
            bool: True if file was written successfully
        """
        debug_wav_path = f"tts_debug_{int(time.time())}.wav"
        
        log_print(f"💾 Starting to write debug WAV file: {debug_wav_path}", INFO)
        log_print(f"💾 Input: {len(pcm_buffer)} bytes PCM, {sample_rate}Hz, received_done={received_done}", DEBUG)
        
        try:
            # Validate input
            if len(pcm_buffer) == 0:
                log_print(f"❌ No audio data to write", ERROR)
                return False
            
            # Ensure byte alignment for 16-bit audio
            if len(pcm_buffer) % 2 != 0:
                log_print(f"🔧 Trimming 1 byte for alignment", DEBUG)
                pcm_buffer = pcm_buffer[:-1]
            
            if len(pcm_buffer) == 0:
                log_print(f"❌ No aligned audio data to write", ERROR)
                return False
            
            # Calculate expected duration
            num_samples = len(pcm_buffer) // 2  # 2 bytes per sample
            expected_duration = num_samples / sample_rate
            
            log_print(f"💾 Creating WAV file: {num_samples} samples, expected duration: {expected_duration:.2f}s", DEBUG)
            
            # Create WAV file
            with wave.open(debug_wav_path, 'wb') as wav_file:
                wav_file.setnchannels(1)      # Mono
                wav_file.setsampwidth(2)      # 16-bit = 2 bytes
                wav_file.setframerate(sample_rate)
                wav_file.writeframes(pcm_buffer)
            
            # Verify the written file
            try:
                with wave.open(debug_wav_path, 'rb') as verify_wav:
                    actual_frames = verify_wav.getnframes()
                    actual_rate = verify_wav.getframerate()
                    actual_duration = actual_frames / actual_rate
                    
                    log_print(f"✅ Debug WAV file written successfully", INFO)
                    log_print(f"💾 File: {debug_wav_path}", INFO)
                    log_print(f"💾 Duration: {actual_duration:.2f}s", INFO)
                    log_print(f"💾 Sample rate: {actual_rate}Hz", DEBUG)
                    log_print(f"💾 Channels: {verify_wav.getnchannels()}", DEBUG)
                    log_print(f"💾 Sample width: {verify_wav.getsampwidth()} bytes", DEBUG)
                    
                    # Check for duration mismatch
                    if abs(actual_duration - expected_duration) > 0.1:
                        log_print(f"⚠️  Duration mismatch: expected {expected_duration:.2f}s, got {actual_duration:.2f}s", WARNING)
                    
                    return True
                    
            except Exception as verify_error:
                log_print(f"⚠️  Could not verify WAV file: {verify_error}", WARNING)
                log_print(f"✅ Debug WAV file written (unverified): {debug_wav_path}", INFO)
                log_print(f"💾 File size: {os.path.getsize(debug_wav_path)} bytes", DEBUG)
                return True
        
        except Exception as e:
            log_print(f"❌ Failed to write debug WAV file: {e}", ERROR)
            
            # Fallback: save raw PCM data
            try:
                raw_path = f"tts_raw_{int(time.time())}.bin"
                with open(raw_path, 'wb') as f:
                    f.write(pcm_buffer)
                log_print(f"💾 Saved raw PCM data to: {raw_path} ({len(pcm_buffer)} bytes)", INFO)
            except Exception as raw_error:
                log_print(f"❌ Failed to save raw data: {raw_error}", ERROR)
            
            return False
                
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
                            log_print(f"🔊 Playing audio: {len(audio_data)} samples @ 22050Hz", DEBUG)
                            await self._audio_player.play_audio(audio_data, 22050)
                except Exception as e:
                    log_print(f"⚠️  Streaming chunk error: {e}", WARNING)
                    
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
        
        # Clear speaking state (allows STT to resume VAD)
        async with self._speaking_lock:
            self._speaking_state["is_speaking"] = False
        log_print("🔄 TTS: Speaking state cleared", INFO)
        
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
                log_print(f"🗣️  TTS Final flush ({len(final_text)} chars): '{final_text[:60]}...'" if len(final_text) > 200 else f"🗣️  TTS Final flush: '{final_text}'", INFO)
                await self._generate_audio(final_text, direction)
            
            # Reset buffer for next conversation
            self._buffer_manager.reset()
            
            # Restart timeout monitor
            self._timeout_event = asyncio.Event()
            self._timeout_task = asyncio.create_task(self._timeout_monitor())
            
            await super().process_frame(frame, direction)
            return
        
        await super().process_frame(frame, direction)