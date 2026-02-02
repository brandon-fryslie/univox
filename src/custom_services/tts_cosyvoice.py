import os
import uuid
import asyncio
import aiohttp
import websockets
import json
import re
import time
import hashlib
import numpy as np
import scipy.io.wavfile as wav
import subprocess
import shutil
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
from ..utils import log_print, get_timestamp

# Load TTS timeout from environment (default: 30s, F5: 300s)
TTS_TIMEOUT = int(os.getenv("TTS_TIMEOUT", "30"))

# Enable WebSocket streaming for TTS (set to false to use HTTP POST)
TTS_USE_WEBSOCKET = os.getenv("TTS_USE_WEBSOCKET", "true").lower() == "true"

# Optimized buffer settings for better responsiveness
MAX_BUFFER_SIZE = int(os.getenv("TTS_MAX_BUFFER_SIZE", "200"))  # Reduced from 500
BUFFER_TIMEOUT_SECONDS = float(os.getenv("TTS_BUFFER_TIMEOUT", "1.0"))  # Reduced from 3.0
MIN_BUFFER_SIZE_FOR_TIMEOUT = int(os.getenv("TTS_MIN_BUFFER_SIZE", "50"))  # Reduced from 100

# Streaming chunk size for real-time audio delivery
STREAMING_CHUNK_SIZE = int(os.getenv("TTS_STREAMING_CHUNK_SIZE", "1024"))

# Enable direct audio streaming (bypass file I/O)
ENABLE_DIRECT_STREAMING = os.getenv("TTS_DIRECT_STREAMING", "true").lower() == "true"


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
    
    def add_text(self, text: str) -> Optional[str]:
        """
        Add text to buffer and return text ready for TTS if available.
        
        Returns:
            Text segment ready for TTS, or None if buffer should accumulate more.
        """
        if not text:
            return None
        
        # Add text to buffer - don't strip, preserve spaces between words
        self._pending_text += text
        
        # Check for duplicates
        if self._is_duplicate(self._pending_text.strip()):
            # Clear pending if it's a duplicate
            self._pending_text = ""
            return None
        
        # Check if we have a good sentence boundary
        boundary_pos, boundary_type = self._find_boundary_position(self._pending_text)
        
        if boundary_pos:
            # We found a boundary - extract the text up to this point
            text_to_send = self._pending_text[:boundary_pos].strip()
            remaining = self._pending_text[boundary_pos:].strip()
            
            # Verify it's not a duplicate and has sufficient content
            if text_to_send and not self._is_duplicate(text_to_send):
                self._mark_sent(text_to_send)
                self._pending_text = remaining
                self._last_send_time = time.time()
                
                # Create segment for tracking
                segment = BufferSegment(
                    text=text_to_send,
                    boundary_type=boundary_type,
                    is_complete_sentence=(boundary_type == SentenceBoundary.STRONG)
                )
                self._segments.append(segment)
                
                return text_to_send
        
        # Check if buffer is getting too large - force a split
        if len(self._pending_text) >= self.max_buffer_size:
            # Find the last space to break at
            last_space = self._pending_text.rfind(' ', self.min_buffer_size, self.max_buffer_size)
            if last_space > self.min_buffer_size:
                text_to_send = self._pending_text[:last_space].strip()
                remaining = self._pending_text[last_space:].strip()
            else:
                # No good space found, break at max
                text_to_send = self._pending_text[:self.max_buffer_size].strip()
                remaining = self._pending_text[self.max_buffer_size:].strip()
            
            if text_to_send and not self._is_duplicate(text_to_send):
                self._mark_sent(text_to_send)
                self._pending_text = remaining
                self._last_send_time = time.time()
                
                segment = BufferSegment(
                    text=text_to_send,
                    boundary_type=None,
                    is_complete_sentence=False
                )
                self._segments.append(segment)
                
                return text_to_send
        
        return None
    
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
    """Direct audio player that bypasses file I/O for better performance."""
    
    def __init__(self):
        self._audio_thread = None
        self._audio_queue = asyncio.Queue()
        self._playing = False
        self._lock = threading.Lock()
        
    async def play_audio(self, audio_data: np.ndarray, sample_rate: int):
        """Play audio directly without file I/O."""
        if ENABLE_DIRECT_STREAMING:
            # Use pyaudio or sounddevice for direct streaming
            try:
                import sounddevice as sd
                # Play audio asynchronously
                sd.play(audio_data, sample_rate, blocking=False)
                log_print(f"🔊 Direct audio playback started ({len(audio_data)} samples)")
            except ImportError:
                log_print("⚠️  sounddevice not available, falling back to file-based playback")
                # Fall back to file-based playback
                await self._fallback_playback(audio_data, sample_rate)
        else:
            # Use existing file-based playback
            await self._fallback_playback(audio_data, sample_rate)
    
    async def _fallback_playback(self, audio_data: np.ndarray, sample_rate: int):
        """Fallback to file-based playback."""
        filename = f"tts_{uuid.uuid4().hex[:6]}.wav"
        lock_file = "speaking.lock"
        
        try:
            # Create lock file to prevent STT from processing during playback
            with open(lock_file, "w") as f:
                f.write("1")
            
            # Write audio file
            wav.write(filename, sample_rate, audio_data)
            
            # Try available playback methods
            played = False
            
            # Method 1: aplay (ALSA) - preferred
            if shutil.which("aplay") and not played:
                try:
                    subprocess.run(
                        ["aplay", "-q", filename],
                        check=True,
                        capture_output=True,
                        timeout=60
                    )
                    played = True
                    log_print(f"🔊 Played via aplay")
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
                    log_print(f"⚠️  aplay failed: {e}")
            
            # Method 2: paplay (PulseAudio)
            if shutil.which("paplay") and not played:
                try:
                    subprocess.run(
                        ["paplay", filename],
                        check=True,
                        capture_output=True,
                        timeout=60
                    )
                    played = True
                    log_print(f"🔊 Played via paplay")
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
                    log_print(f"⚠️  paplay failed: {e}")
            
            # Method 3: ffplay (FFmpeg)
            if shutil.which("ffplay") and not played:
                try:
                    subprocess.run(
                        ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error", filename],
                        check=True,
                        capture_output=True,
                        timeout=60
                    )
                    played = True
                    log_print(f"🔊 Played via ffplay")
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
                    log_print(f"⚠️  ffplay failed: {e}")
            
            if not played:
                log_print(f"❌ No audio playback method succeeded")
                
        except Exception as e:
            log_print(f"❌ Playback Error: {e}")
            
        finally:
            # Always clean up lock file and temp file
            try:
                if os.path.exists(lock_file):
                    os.remove(lock_file)
            except Exception as e:
                log_print(f"⚠️  Failed to remove lock file: {e}")
            
            try:
                if os.path.exists(filename):
                    os.remove(filename)
            except Exception as e:
                log_print(f"⚠️  Failed to remove temp audio file: {e}")


class CosyVoiceTTSService(FrameProcessor):
    def __init__(self, api_url="http://localhost:9001/v1/audio/speech", **kwargs):
        super().__init__(**kwargs)
        
        self.api_url = api_url
        log_print(f"✅ TTS Client Configured: {self.api_url}")
        
        # Detect if we are using the slow F5 engine (Port 9002)
        # We can just check the string, or pass an explicit flag.
        # Checking the URL is the simplest dynamic way.
        self.is_f5 = ":9002" in self.api_url
        if self.is_f5:
            log_print("⚠️  F5-TTS Mode Detected: Timeout extended to 300s.")
        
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
        
        # Track audio playback availability
        self._aplay_available = None  # Will be checked on first use
        self._paplay_available = None
        self._ffplay_available = None
        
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
        self.session = aiohttp.ClientSession()
        self._timeout_event = asyncio.Event()
        
        # Start the timeout monitor task
        self._timeout_task = asyncio.create_task(self._timeout_monitor())
        
        # Perform health check to verify server connectivity
        await self._health_check()
        
        # Check audio playback availability
        await self._check_audio_playback_availability()
        
        # Start streaming task if enabled
        if self._streaming_enabled:
            self._streaming_task = asyncio.create_task(self._streaming_worker())

    async def stop(self):
        # Cancel timeout monitor
        if self._timeout_task:
            self._timeout_task.cancel()
            try:
                await self._timeout_task
            except asyncio.CancelledError:
                pass
        
        # Cancel streaming task
        if hasattr(self, '_streaming_task') and self._streaming_task:
            self._streaming_task.cancel()
            try:
                await self._streaming_task
            except asyncio.CancelledError:
                pass
        
        # Cancel any pending generation
        if self._current_task:
            self._current_task.cancel()
            try:
                await self._current_task
            except asyncio.CancelledError:
                pass
        
        if self.session:
            await self.session.close()
        
        # Flush any remaining text
        final_text = self._buffer_manager.flush_remaining()
        if final_text:
            log_print(f"📝 Flushing final text: '{final_text[:50]}...' " if len(final_text) > 50 else f"📝 Flushing final text: '{final_text}'")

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
        """Check for timeout flush opportunity."""
        text = self._buffer_manager.should_flush_on_timeout()
        if text:
            log_print(f"⏰ Timeout flush: sending buffered text ({len(text)} chars): '{text[:60]}...'" if len(text) > 60 else f"⏰ Timeout flush: sending buffered text: '{text}'")
            await self._generate_audio(text, direction)
    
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
                        log_print(f"✅ TTS Server healthy: {health_url}")
                        # Reset circuit breaker on successful health check
                        self._circuit_open = False
                        self._failure_count = 0
                    else:
                        log_print(f"⚠️  TTS Server status: {status}")
                else:
                    log_print(f"⚠️  TTS Server health check failed: HTTP {resp.status}")
        except Exception as e:
            log_print(f"⚠️  Could not connect to TTS server: {e}")
            log_print(f"   (Is the TTS container running? 'docker compose up tts-cosyvoice')")
    
    async def _check_audio_playback_availability(self):
        """Check which audio playback tools are available."""
        # Check aplay (ALSA)
        self._aplay_available = shutil.which("aplay") is not None
        if not self._aplay_available:
            log_print("⚠️  aplay not found - ALSA audio playback unavailable")
        
        # Check paplay (PulseAudio)
        self._paplay_available = shutil.which("paplay") is not None
        if not self._paplay_available:
            log_print("⚠️  paplay not found - PulseAudio playback unavailable")
        
        # Check ffplay (FFmpeg)
        self._ffplay_available = shutil.which("ffplay") is not None
        if not self._ffplay_available:
            log_print("⚠️  ffplay not found - FFmpeg playback unavailable")
        
        if not any([self._aplay_available, self._paplay_available, self._ffplay_available]):
            log_print("❌ WARNING: No audio playback tools found! Audio will not play.")
            log_print("   Install one of: alsa-utils (aplay), pulseaudio-utils (paplay), or ffmpeg (ffplay)")
    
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
                log_print("🔄 Circuit breaker timeout, attempting to close circuit")
                self._circuit_open = False
                self._failure_count = 0
            else:
                log_print("⚠️  Circuit breaker is OPEN, skipping TTS request")
                return
        
        # Use bulkhead to limit concurrent requests
        async with self._semaphore:
            if not self.session:
                self.session = aiohttp.ClientSession()
            
            # Validate text before processing
            if not self._is_valid_tts_text(text):
                log_print(f"⏭️  Skipping invalid/short text for TTS: '{text[:30]}...' " if len(text) > 30 else f"⏭️  Skipping invalid/short text for TTS: '{text}'")
                return
            
            log_print(f"🔊 Sending to {self.api_url}: '{text[:80]}...' " if len(text) > 80 else f"🔊 Sending to {self.api_url}: '{text}'")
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
                log_print(f"❌ TTS Error: {e}")
                
                # Open circuit breaker if too many failures
                if self._failure_count >= self._max_failures:
                    self._circuit_open = True
                    self._last_failure_time = time.time()
                    log_print(f"⚠️  Circuit breaker OPENED after {self._failure_count} failures")
            
            await self.push_frame(TTSStoppedFrame(), direction)
    
    async def _generate_audio_http(self, text: str, direction):
        """Generate audio using HTTP POST (non-streaming)."""
        # --- DYNAMIC TIMEOUT LOGIC ---
        # F5 (CPU) needs 5 minutes. Others use TTS_TIMEOUT from env (default 30s).
        timeout_seconds = 300 if self.is_f5 else TTS_TIMEOUT
        timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        
        try:
            async with self.session.post(  # type: ignore
                self.api_url, 
                json={"text": text, "speaker_id": "univox"},
                timeout=timeout 
            ) as response:
                
                if response.status != 200:
                    log_print(f"❌ TTS Server Error: {response.status}")
                    # Print body for debugging errors
                    try:
                        err_text = await response.text()
                        log_print(f"   Details: {err_text}")
                    except: pass
                    return
                
                audio_bytes = await response.read()
                
                if len(audio_bytes) > 0:
                    if self.is_f5:
                        log_print(f"✅ F5 Audio Received ({len(audio_bytes)} bytes). Playing...")
                    
                    audio_data = np.frombuffer(audio_bytes, dtype=np.int16)
                    # 24000 is generally safe for all 3 engines
                    await self._audio_player.play_audio(audio_data, 24000)
        
        except asyncio.TimeoutError:
            log_print(f"❌ TTS Timeout: Server took longer than {timeout_seconds}s.")
        except Exception as e:
            log_print(f"❌ TTS Client Error: {e}")
    
    async def _generate_audio_websocket(self, text: str, direction):
        """Generate audio using WebSocket streaming for lower latency."""
        # Convert HTTP URL to WebSocket URL
        ws_url = self.api_url.replace('http://', 'ws://').replace('https://', 'wss://')
        ws_url = ws_url.replace('/v1/audio/speech', '/v1/audio/speech/stream')
        
        timeout_seconds = 300 if self.is_f5 else TTS_TIMEOUT
        audio_chunks = []
        
        try:
            log_print(f"🔌 Establishing WebSocket connection to: {ws_url}")
            # Use ping_timeout and ping_interval instead of timeout for websockets library
            async with websockets.connect(
                ws_url, 
                ping_timeout=timeout_seconds,
                ping_interval=20
            ) as websocket:
                log_print(f"📤 Sending text via WebSocket: '{text[:60]}...'" if len(text) > 60 else f"📤 Sending text via WebSocket: '{text}'")
                await websocket.send(json.dumps({"text": text}))
                
                # Receive audio chunks
                while True:
                    try:
                        message = await asyncio.wait_for(websocket.recv(), timeout=30)
                        
                        # Check for completion marker
                        if isinstance(message, str):
                            data = json.loads(message)
                            if data.get("done"):
                                log_print(f"✅ WebSocket streaming complete")
                                break
                            elif data.get("error"):
                                log_print(f"❌ WebSocket Error: {data['error']}")
                                return
                        else:
                            # Binary audio data
                            audio_chunks.append(message)
                            
                            # If streaming is enabled, send chunks immediately
                            if self._streaming_enabled:
                                await self._streaming_queue.put(message)
                            
                    except asyncio.TimeoutError:
                        log_print(f"❌ WebSocket Timeout after {timeout_seconds}s")
                        break
                
                # Play received audio
                if audio_chunks:
                    combined = b''.join(audio_chunks)
                    
                    log_print(f"📦 Received {len(combined)} bytes via WebSocket")
                    
                    # Check if it's a valid WAV file (starts with RIFF)
                    if combined.startswith(b'RIFF'):
                        # Valid WAV - parse and play
                        log_print(f"✅ Valid WAV format detected")
                        
                        # Skip WAV header (44 bytes) for raw audio playback
                        # Or use the full data if your player supports WAV
                        audio_data = np.frombuffer(combined[44:], dtype=np.int16)
                        
                        # Validate audio content
                        if len(audio_data) == 0:
                            log_print(f"⚠️  Empty audio data after parsing")
                            return
                        
                        # Check for silence (all zeros)
                        non_silent_samples = np.count_nonzero(audio_data)
                        if non_silent_samples < 100:
                            log_print(f"⚠️  Audio is mostly silence ({non_silent_samples} non-zero samples), skipping")
                            return
                        
                        log_print(f"✅ Playing {len(audio_data)} samples...")
                        await self._audio_player.play_audio(audio_data, 22000)
                    else:
                        # Raw audio data - try to play it anyway
                        log_print(f"⚠️  Not WAV format, trying raw audio...")
                        try:
                            audio_data = np.frombuffer(combined, dtype=np.int16)
                            if len(audio_data) > 0:
                                log_print(f"✅ Playing {len(audio_data)} samples as raw audio...")
                                await self._audio_player.play_audio(audio_data, 22000)
                            else:
                                log_print(f"⚠️  Empty audio data")
                        except Exception as e:
                            log_print(f"❌ Failed to play raw audio: {e}")
                else:
                    log_print("⚠️  No audio data received via WebSocket")
                    
        except (ConnectionRefusedError, OSError) as conn_err:
            log_print(f"❌ WebSocket connection refused: {conn_err}. Falling back to HTTP...")
            # Fall back to HTTP if WebSocket fails
            await self._generate_audio_http(text, direction)
        except Exception as e:
            log_print(f"❌ WebSocket Error: {e}. Falling back to HTTP...")
            # Fall back to HTTP if WebSocket fails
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
            log_print(f"❌ Streaming worker error: {e}")
    
    async def _handle_conversation_reset(self, direction):
        """Handle conversation reset by clearing buffers and cancelling pending tasks."""
        log_print("🔄 TTS: Handling conversation reset")
        
        # Cancel any pending TTS generation
        if self._current_task and not self._current_task.done():
            self._current_task.cancel()
            try:
                await asyncio.wait_for(self._current_task, timeout=1.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            log_print("🔄 TTS: Cancelled pending generation task")
        
        # Reset the buffer manager
        self._buffer_manager.reset()
        log_print("🔄 TTS: Buffer manager reset")
        
        # Ensure lock file is cleaned up
        lock_file = "speaking.lock"
        if os.path.exists(lock_file):
            try:
                os.remove(lock_file)
                log_print("🔄 TTS: Cleaned up speaking.lock")
            except Exception as e:
                log_print(f"⚠️  TTS: Failed to cleanup speaking.lock: {e}")
        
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
            log_print(f"🔤 TTS Received TextFrame: '{text}'")
            
            # Accept ALL text from LLM - remove strict validation to preserve complete responses
            # The LLM should be trusted to provide valid text
            # Only filter out completely empty/None text
            if not text:
                log_print(f"⚠️  TTS TextFrame REJECTED - empty text")
                return
            
            # Add text to buffer and check if we should send
            text_to_send = self._buffer_manager.add_text(text)
            
            if text_to_send:
                # Log what we're about to send to TTS
                log_print(f"🗣️  TTS Buffer flush ({len(text_to_send)} chars): '{text_to_send[:60]}...'" if len(text_to_send) > 60 else f"🗣️  TTS Buffer flush: '{text_to_send}'")
                
                # Validate the buffered text too
                if not self._is_valid_tts_text(text_to_send):
                    return
                    
                # Create task for concurrent processing with better error handling
                if self._current_task and not self._current_task.done():
                    # Cancel previous task to avoid overlap
                    self._current_task.cancel()
                    try:
                        await self._current_task
                    except asyncio.CancelledError:
                        pass
                
                self._current_task = asyncio.create_task(
                    self._generate_audio(text_to_send, direction)
                )
            
            # Check for timeout-based flush with more frequent checking
            await self._check_and_flush_timeout(direction)
            
            return
        
        if isinstance(frame, LLMFullResponseEndFrame):
            log_print("📋 LLM Response End Frame received - flushing remaining TTS buffer")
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
                log_print(f"🗣️  TTS Final flush ({len(final_text)} chars): '{final_text[:60]}...'" if len(final_text) > 60 else f"🗣️  TTS Final flush: '{final_text}'")
                await self._generate_audio(final_text, direction)
            
            # Reset buffer for next conversation
            self._buffer_manager.reset()
            
            # Restart timeout monitor
            self._timeout_event = asyncio.Event()
            self._timeout_task = asyncio.create_task(self._timeout_monitor())
            
            await super().process_frame(frame, direction)
            return
        
        await super().process_frame(frame, direction)