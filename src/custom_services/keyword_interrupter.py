"""
Keyword Barge-In Processor Module
==================================

A custom Pipecat FrameProcessor that uses OpenWakeWord to detect specific
keywords (e.g., 'Stop', 'Wait', 'Hold on') and trigger immediate interruption
of TTS playback for low-latency barge-in functionality.

Features:
    - Local keyword detection using OpenWakeWord (no cloud latency)
    - Configurable detection threshold (default: 0.8)
    - Automatic resampling from 24kHz to 16kHz if needed
    - Buffering for OpenWakeWord's 1280-sample chunk requirement
    - Configurable keyword models (built-in or custom .onnx files)
    - Background processing for simultaneous TTS output and wake word detection

Architecture:
    User Audio Input (from transport.input())
         |
         v
    +---------------------+
    | KeywordInterrupter  |  <-- Runs in pipeline, processes audio frames
    | (Background Task)  |      simultaneously with TTS output
    +---------------------+
         |
         v
    OpenWakeWord Detection (probability > threshold)
         |
         v
    InterruptionFrame --> Stops TTS immediately

Configuration (via .env):
    KEYWORD_BARGE_IN_ENABLED: Enable/disable the feature (default: true)
    KEYWORD_DETECTION_THRESHOLD: Probability threshold for detection (default: 0.8)
    KEYWORD_MODELS: Comma-separated list of keyword models to load
    HOST_WAKEWORD_MODELS: Path to custom wake word models directory
    KEYWORD_DEBUG_LOGGING: Enable verbose debug logging (default: false)
"""

# =============================================================================
# Standard Library Imports
# =============================================================================
import os
import asyncio
import time
import threading
from pathlib import Path
from typing import Optional, List, Set, Dict, Any
from queue import Queue
from concurrent.futures import ThreadPoolExecutor

# =============================================================================
# Third-Party Imports
# =============================================================================
import numpy as np
from dotenv import load_dotenv
from loguru import logger

# Optional imports for keyword detection (requires Python 3.11 for tflite-runtime)
# If these fail to import, the KeywordInterrupter will be disabled
try:
    from scipy import signal as scipy_signal
    SCIPY_AVAILABLE = True
except ImportError:
    SCIPY_AVAILABLE = False
    logger.warning("[KeywordInterrupter] scipy not available - keyword detection disabled")

try:
    from openwakeword import Model
    OPENWAKEWORD_AVAILABLE = True
except ImportError:
    OPENWAKEWORD_AVAILABLE = False
    logger.warning("[KeywordInterrupter] openwakeword not available - keyword detection disabled. "
                   "Install with: pip install openwakeword>=0.6.0 (requires Python 3.11)")
try:
    from openwakeword.model import Model
    OPENWAKEWORD_AVAILABLE = True
except ImportError:
    OPENWAKEWORD_AVAILABLE = False
    Model = None  # Placeholder to prevent "NameError" if missing

# =============================================================================
# Pipecat Framework Imports
# =============================================================================
from pipecat.frames.frames import (
    AudioRawFrame,
    Frame,
    InterruptionFrame,
    StartFrame,
    StopFrame,
    UserStartedSpeakingFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

# =============================================================================
# Environment Configuration
# =============================================================================
load_dotenv()

# =============================================================================
# Constants & Configuration
# =============================================================================

# Feature flag: Enable/disable keyword barge-in functionality
KEYWORD_BARGE_IN_ENABLED = os.getenv("KEYWORD_BARGE_IN_ENABLED", "true").lower() == "true"

# Detection threshold: Minimum probability to trigger interruption (0.0 - 1.0)
KEYWORD_DETECTION_THRESHOLD = float(os.getenv("KEYWORD_DETECTION_THRESHOLD", "0.8"))

# Keyword models to load (comma-separated)
# Available built-in models from OpenWakeWord:
#   - hey_jarvis: Detects "hey jarvis"
#   - hey_mycroft: Detects "hey mycroft"  
#   - alexa: Detects "alexa"
#   - hey_rhasspy: Detects "hey rhasspy"
# Note: "stop" is NOT a built-in model - you need a custom .onnx model for that
# See: https://github.com/dscripka/openWakeWord#available-models
KEYWORD_MODELS = os.getenv("KEYWORD_MODELS","hey_jarvis").split(",")  # Default to 'hey jarvis' (valid built-in model)

# Built-in models cache directory (models are auto-downloaded here on first use)
# Inside Docker, this maps to a volume for persistence
HOST_WAKEWORD_MODELS_BUILTIN = os.getenv("HOST_WAKEWORD_MODELS_BUILTIN", "/app/openWakeWord/built-in")

# Custom model path (for custom .onnx wake word models)
# Set HOST_WAKEWORD_MODELS_CUSTOM in .env to use custom models
# Custom models are optional - if not provided, only built-in models are used
HOST_WAKEWORD_MODELS_CUSTOM = os.getenv("HOST_WAKEWORD_MODELS_CUSTOM", "")
HOST_KEYWORD_MODELS_CUSTOM= os.getenv("HOST_KEYWORD_MODELS_CUSTOM", "")

# Debug logging: Enable verbose logging for troubleshooting
KEYWORD_DEBUG_LOGGING = os.getenv("KEYWORD_DEBUG_LOGGING", "false").lower() == "true"

# OpenWakeWord expects 16kHz audio
OWW_SAMPLE_RATE = 16000

# OpenWakeWord requires chunks of 1280 samples (80ms at 16kHz)
OWW_CHUNK_SIZE = 1280

# Cooldown period between detections (in seconds) to prevent rapid-fire interruptions
KEYWORD_COOLDOWN_SECS = float(os.getenv("KEYWORD_COOLDOWN_SECS", "1.0"))

# Audio queue max size (for background processing)
AUDIO_QUEUE_MAX_SIZE = 100


# =============================================================================
# KeywordInterrupter FrameProcessor
# =============================================================================

class KeywordInterrupter(FrameProcessor):
    """
    A Pipecat FrameProcessor that detects keywords using OpenWakeWord
    and triggers immediate TTS interruption for low-latency barge-in.
    
    This processor runs keyword detection in a background thread, allowing
    simultaneous TTS output and wake word detection. When a keyword is detected,
    it immediately pushes an InterruptionFrame to stop the TTS.
    
    Architecture:
        1. Audio frames flow through the pipeline (from transport.input())
        2. This processor receives AudioRawFrame and queues them for detection
        3. A background thread processes the queue and runs OpenWakeWord inference
        4. When a keyword is detected, an InterruptionFrame is pushed downstream
        5. The TTS service receives the InterruptionFrame and stops playback
    
    This design ensures:
        - TTS output can continue while wake word detection runs
        - Low-latency interruption when keyword is detected
        - No blocking of the main pipeline
    
    Attributes:
        _enabled: Whether the processor is enabled
        _threshold: Detection probability threshold
        _models: List of keyword models to detect
        _model_paths: Paths to custom .onnx models (if any)
        _audio_buffer: Buffer for accumulating audio samples
        _input_sample_rate: Sample rate of incoming audio
        _oww_model: OpenWakeWord model instance
        _last_detection_time: Timestamp of last detection (for cooldown)
        _detected_keywords: Set of keywords detected in current session
        _audio_queue: Queue for background processing
        _detection_thread: Background thread for wake word detection
        _running: Flag to control background thread
    
    Example:
        >>> interrupter = KeywordInterrupter(input_sample_rate=16000)
        >>> # Add to pipeline - processes audio while TTS plays
        >>> pipeline = Pipeline([
        ...     transport.input(),
        ...     interrupter,  # <-- Detects keywords from user audio
        ...     stt,
        ...     user_agg,
        ...     llm,
        ...     tts,          # <-- TTS plays while interrupter listens
        ...     transport.output(),
        ... ])
    """
    
    def __init__(
        self,
        input_sample_rate: int = 16000,
        enabled: Optional[bool] = None,
        threshold: Optional[float] = None,
        keywords: Optional[List[str]] = None,
        model_paths: Optional[List[str]] = None,
        **kwargs
    ):
        """
        Initialize the KeywordInterrupter processor.
        
        Args:
            input_sample_rate: Sample rate of incoming audio (16000 or 24000)
            enabled: Override the KEYWORD_BARGE_IN_ENABLED env var
            threshold: Override the KEYWORD_DETECTION_THRESHOLD env var
            keywords: Override the KEYWORD_MODELS env var
            model_paths: Override the HOST_WAKEWORD_MODELS env var (custom .onnx paths)
            **kwargs: Additional arguments passed to FrameProcessor
        """
        super().__init__(**kwargs)
        
        # Configuration (use env vars as defaults)
        self._enabled = enabled if enabled != None else KEYWORD_BARGE_IN_ENABLED
        self._threshold = threshold if threshold != None else KEYWORD_DETECTION_THRESHOLD
        # Env var might be "hold_on, stop" -> split to list
        env_keywords = os.getenv("KEYWORD_MODELS", "hey_jarvis").split(",")
        # Use argument if provided, otherwise use parsed env var
        self._keywords = [k.strip() for k in (keywords if keywords else env_keywords) if k.strip()]

        # Custom model paths
        self._model_paths = model_paths if model_paths else self._resolve_model_paths()
        
        # Audio processing state
        self._audio_buffer: np.ndarray = np.array([], dtype=np.float32)
        self._input_sample_rate = input_sample_rate
        
        # OpenWakeWord model (lazy-loaded)
        self._oww_model = None
        self._oww_initialized = False
        self._oww_lock = threading.Lock()
        
        # Detection state
        self._last_detection_time: float = 0.0
        self._detected_keywords: Set[str] = set()
        
        # Background processing (for simultaneous TTS and wake word detection)
        self._audio_queue: Queue = Queue(maxsize=AUDIO_QUEUE_MAX_SIZE)
        self._detection_thread: Optional[threading.Thread] = None
        self._running = False
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        
        # Frame counter for debugging
        self._frame_count = 0
        
        # Log initialization
        self._log_initialization()
    
    def _resolve_model_paths(self) -> List[str]:
        """
        Resolve model paths from HOST_WAKEWORD_MODELS_CUSTOM environment variables.
        
        Priority:
            1. HOST_WAKEWORD_MODELS_CUSTOM (new preferred)
        
        Supports:
            - Directory path: All .onnx files in the directory are loaded
            - Single file path: The specific .onnx file is loaded
            - Comma-separated paths: Multiple paths are supported
        
        Returns:
            List of paths to .onnx model files (empty if no custom models)
        """
        paths = []
        
        # Check custom models path (preferred)
        custom_path = HOST_WAKEWORD_MODELS_CUSTOM
        if not custom_path:
            logger.info("CUSTOM [KeywordInterrupter] No custom models path configured")
            return paths
        
        # Split by comma for multiple paths
        raw_paths = [p.strip() for p in custom_path.split(",")]
        
        for raw_path in raw_paths:
            path = Path(raw_path)
            
            if not path.exists():
                logger.warning(f"WARN [KeywordInterrupter] Custom model path does not exist: {raw_path}")
                continue
            
            if path.is_dir():
                # Directory: find all .onnx files
                onnx_files = list(path.glob("*.onnx"))
                paths.extend([str(f) for f in onnx_files])
                if onnx_files:
                    logger.info(f"DIR [KeywordInterrupter] Found {len(onnx_files)} custom models in {raw_path}")
            elif path.suffix == ".onnx":
                # Single .onnx file
                paths.append(str(path))
                logger.info(f"FILE [KeywordInterrupter] Found custom model: {raw_path}")
        
        return paths
    
    def _log_initialization(self) -> None:
        """Log the processor configuration at initialization."""
        logger.info("=" * 60)
        logger.info("INIT [KeywordInterrupter] Initialization Check")
        logger.info(f"DEPENDENCIES [KeywordInterrupter] OPENWAKEWORD_AVAILABLE={OPENWAKEWORD_AVAILABLE}")
        logger.info(f"DEPENDENCIES [KeywordInterrupter] SCIPY_AVAILABLE={SCIPY_AVAILABLE}")
        logger.info(f"CONFIG [KeywordInterrupter] KEYWORD_BARGE_IN_ENABLED={KEYWORD_BARGE_IN_ENABLED}")
        
        if not self._enabled:
            logger.info("DISABLED [KeywordInterrupter] DISABLED via configuration or missing dependencies")
            logger.info("=" * 60)
            return
        
        logger.info("=" * 60)
        logger.info("INIT [KeywordInterrupter] Initialized")
        logger.info(f"KEYWORDS [KeywordInterrupter] Keywords: {self._keywords}")
        logger.info(f"THRESHOLD [KeywordInterrupter] Threshold: {self._threshold}")
        logger.info(f"RATE [KeywordInterrupter] Input Sample Rate: {self._input_sample_rate}Hz")
        logger.info(f"COOLDOWN [KeywordInterrupter] Cooldown: {KEYWORD_COOLDOWN_SECS}s")
        logger.info(f"DEBUG [KeywordInterrupter] Debug Logging: {KEYWORD_DEBUG_LOGGING}")
        if self._model_paths:
            logger.info(f"MODELS [KeywordInterrupter] Custom Models: {self._model_paths}")
        logger.info("=" * 60)
    
    def _initialize_openwakeword(self) -> bool:
        """
        Initialize the OpenWakeWord model.
        Loads specific models defined in KEYWORD_MODELS (self._keywords).
        """
        # Quick exit if already initialized
        if self._oww_initialized:
            return self._oww_model is not None

        self._oww_initialized = True

        # 1. Critical Dependencies Check
        # Satisfies Pylance (reportOptionalCall) and runtime safety
        if not OPENWAKEWORD_AVAILABLE or Model is None:
            logger.warning("WARN [KeywordInterrupter] OpenWakeWord not available (Import failed). Detection disabled.")
            self._enabled = False
            return False
        
        if not SCIPY_AVAILABLE:
            logger.warning("WARN [KeywordInterrupter] Scipy not available. Detection disabled.")
            self._enabled = False
            return False

        try:
            logger.info("LOAD [KeywordInterrupter] Starting initialization...")

            # 2. Prepare Support Models (The "Monkey Patch")
            # We copy melspectrogram/embedding models from your custom path to the library's internal path
            # This fixes the "unexpected keyword argument" error by allowing standard loading.
            import openwakeword
            import shutil

#openWakeWord requires two support models (melspectrogram.onnx and embedding_model.onnx) to run any wake word.
#By default, the library looks for them in its installation folder (/usr/local/lib/python3.11/site-packages/...), 
# but that folder is empty or missing the models because we downloaded them to a custom location 
# (/app/wakeword_models/built-in).
#You must tell Model() where to find these support files using the melspectrogram_model_path and embedding_model_path arguments.

            # Define source paths (using your global variable)
            source_melspec = os.path.join(HOST_WAKEWORD_MODELS_BUILTIN, "melspectrogram.onnx")
            source_embedding = os.path.join(HOST_WAKEWORD_MODELS_BUILTIN, "embedding_model.onnx")

            # Define target paths (inside the library)
            lib_dir = os.path.dirname(openwakeword.__file__)
            target_dir = os.path.join(lib_dir, "resources", "models")
            os.makedirs(target_dir, exist_ok=True)

            target_melspec = os.path.join(target_dir, "melspectrogram.onnx")
            target_embedding = os.path.join(target_dir, "embedding_model.onnx")

            # Copy if missing (Safety check)
            if os.path.exists(source_melspec) and not os.path.exists(target_melspec):
                logger.info(f"PATCH [KeywordInterrupter] Copying support model to: {target_melspec}")
                shutil.copy(source_melspec, target_melspec)
            
            if os.path.exists(source_embedding) and not os.path.exists(target_embedding):
                logger.info(f"PATCH [KeywordInterrupter] Copying support model to: {target_embedding}")
                shutil.copy(source_embedding, target_embedding)

            # 3. Resolve Model Paths
            desired_models = self._keywords 
            if not desired_models:
                logger.warning("WARN [KeywordInterrupter] No models specified in KEYWORD_MODELS.")
                return False

            # Use your global variables for search paths
            search_paths = [
                ("Custom Keyword", HOST_KEYWORD_MODELS_CUSTOM),
                ("Custom Wake Word", HOST_WAKEWORD_MODELS_CUSTOM),
                ("Built-in", HOST_WAKEWORD_MODELS_BUILTIN),
            ]

            models_to_load = []
            found_models = set()

            for model_name in desired_models:
                model_found = False
                for source_name, source_path in search_paths:
                    # Guard against None or non-existent paths
                    if not source_path or not os.path.exists(source_path):
                        continue
                        
                    # Scan directory for matching .onnx files
                    for file in os.listdir(source_path):
                        if model_name in file and file.endswith(".onnx"):
                            full_path = os.path.join(source_path, file)
                            models_to_load.append(full_path)
                            found_models.add(model_name)
                            logger.info(f"FOUND ✅ [{source_name}] '{model_name}' -> {full_path}")
                            model_found = True
                            break 
                    
                    if model_found: break

                if not model_found:
                    logger.warning(f"MISSING ❌ [KeywordInterrupter] '{model_name}' not found in any path.")

            if not models_to_load:
                logger.error("ERROR [KeywordInterrupter] No valid model files found!")
                self._enabled = False
                return False

            # 4. Initialize Engine
            # Note: We do NOT pass melspectrogram_model_path here anymore.
            # The library will find the files we copied to 'target_dir' automatically.
            logger.info(f"INIT [KeywordInterrupter] Loading {len(models_to_load)} models...")
            
            self._oww_model = Model(
                wakeword_models=models_to_load, 
                inference_framework="onnx"
            )

            logger.info(f"READY [KeywordInterrupter] Loaded: {list(found_models)}")
            return True

        except Exception as e:
            logger.error(f"FATAL [KeywordInterrupter] Failed to load OpenWakeWord: {e}")
            self._enabled = False
            self._oww_model = None
            return False
    
    def _start_background_detection(self) -> None:
        """
        Start the background detection thread.
        
        This thread processes audio from the queue and runs OpenWakeWord
        inference, allowing simultaneous TTS output and wake word detection.
        """
        if self._detection_thread and self._detection_thread.is_alive():
            return
        
        self._running = True
        self._detection_thread = threading.Thread(
            target=self._detection_loop,
            daemon=True,
            name="KeywordInterrupter-Detection"
        )
        self._detection_thread.start()
        logger.info("START [KeywordInterrupter] Background detection thread started")
    
    def _stop_background_detection(self) -> None:
        """Stop the background detection thread."""
        self._running = False
        
        # Clear queue to unblock the thread
        while not self._audio_queue.empty():
            try:
                self._audio_queue.get_nowait()
            except:
                break
        
        if self._detection_thread:
            self._detection_thread.join(timeout=2.0)
            self._detection_thread = None
        
        logger.debug("STOP [KeywordInterrupter] Background detection thread stopped")
    
    def _detection_loop(self) -> None:
        """
        Background thread loop for wake word detection.
        
        Continuously processes audio from the queue and runs OpenWakeWord
        inference. When a keyword is detected, schedules an InterruptionFrame
        to be pushed to the main pipeline.
        """
        logger.debug("LOOP [KeywordInterrupter] Detection loop started")
        
        while self._running:
            try:
                # Get audio chunk from queue (blocking with timeout)
                try:
                    chunk = self._audio_queue.get(timeout=0.1)
                except:
                    continue
                
                if chunk is None:
                    continue
                
                # Run detection
                self._run_detection(chunk)
                
            except Exception as e:
                logger.error(f"ERROR [KeywordInterrupter] Detection loop error: {e}")
        
        logger.debug("LOOP [KeywordInterrupter] Detection loop ended")
    
    def _run_detection(self, chunk: np.ndarray) -> None:
        """
        Run OpenWakeWord detection on an audio chunk.
        
        This is called from the background thread. If a keyword is detected,
        it schedules an InterruptionFrame to be pushed to the pipeline.
        
        Args:
            chunk: Audio chunk (1280 float32 samples at 16kHz)
        """
        if not self._oww_model:
            return
        
        try:
            with self._oww_lock:
                # Run OpenWakeWord inference
                predictions = self._oww_model.predict(chunk)
            
            # Check each keyword for detection
            for keyword, probability in predictions.items():
                if probability >= self._threshold:
                    self._handle_keyword_detection_sync(keyword, probability)
                    
        except Exception as e:
            logger.error(f"ERROR [KeywordInterrupter] Detection error: {e}")
    
    def _handle_keyword_detection_sync(self, keyword: str, probability: float) -> None:
        """
        Handle a keyword detection from the background thread.
        
        This method is called from the detection thread and schedules
        the InterruptionFrame to be pushed to the async pipeline.
        
        Args:
            keyword: The detected keyword
            probability: Detection probability (0.0 - 1.0)
        """
        current_time = time.time()
        
        # Check cooldown
        if current_time - self._last_detection_time < KEYWORD_COOLDOWN_SECS:
            if KEYWORD_DEBUG_LOGGING:
                logger.debug(
                    f"COOLDOWN [KeywordInterrupter] Cooldown active, "
                    f"skipping '{keyword}' ({probability:.2f})"
                )
            return
        
        # Update detection state
        self._last_detection_time = current_time
        self._detected_keywords.add(keyword)
        
        # Log the detection
        logger.info(
            f"DETECTED [KeywordInterrupter] DETECTED: '{keyword}' "
            f"(probability: {probability:.2f}, threshold: {self._threshold})"
        )
        
        # Schedule interruption frame to be pushed from async context
        if self._loop:
            asyncio.run_coroutine_threadsafe(
                self._push_interruption_frames(),
                self._loop
            )
    
    async def _push_interruption_frames(self) -> None:
        """
        Push InterruptionFrame to stop TTS.
        
        This is called from the async context when a keyword is detected.
        """
        logger.info("INTERRUPT [KeywordInterrupter] Pushing InterruptionFrame to stop TTS")
        
        # Push InterruptionFrame to stop TTS immediately
        await self.push_frame(InterruptionFrame())
        
        # Push UserStartedSpeakingFrame to signal the pipeline
        await self.push_frame(UserStartedSpeakingFrame())
    
    # -------------------------------------------------------------------------
    # Frame Processing
    # -------------------------------------------------------------------------
    
    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        """
        Process incoming frames from the pipeline.
        
        Handles:
            - StartFrame: Initialize OpenWakeWord model and start background thread
            - AudioRawFrame: Queue audio for background detection
            - StopFrame: Cleanup resources and stop background thread
            - CRITICAL: EXPLICITLY PUSH FRAME DOWNSTREAM
                We use self.push_frame() instead of super().process_frame() 
                to guarantee the STT service receives it immediately.
        Args:
            frame: The incoming frame to process
            direction: The direction of frame flow in the pipeline
        """

        # Pass frame to parent first for standard processing
        # Do both fixes the missing START Frame
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)

        # Skip if disabled
        if not self._enabled:
            return
        
        # Handle pipeline lifecycle frames
        if isinstance(frame, StartFrame):
            await self._handle_start_frame(frame, direction)
        elif isinstance(frame, AudioRawFrame):
            await self._handle_audio_frame(frame, direction)
        elif isinstance(frame, StopFrame):
            await self._handle_stop_frame(frame, direction)
    
    async def _handle_start_frame(self, frame: StartFrame, direction: FrameDirection) -> None:
        """
        Handle StartFrame to initialize the OpenWakeWord model and start background processing.
        
        Args:
            frame: The StartFrame instance
            direction: The frame direction
        """

        logger.debug("START [KeywordInterrupter] Pipeline started")

        try:
        # 1. Capture the event loop (needed for thread callbacks)
            try:
                self._loop = asyncio.get_running_loop()
            except RuntimeError:
                # Fallback if no running loop (rare)
                self._loop = asyncio.new_event_loop()
            
            # Initialize OpenWakeWord model
            # 2. Initialize Model (This might block briefly for I/O)
            # If this takes too long, it delays the 'StartFrame' processing for this node,
            # but since we pushed the frame downstream FIRST in process_frame, 
            # the STT should already be waking up!
            self._initialize_openwakeword()
            
            # Start background detection thread
            self._start_background_detection()

        except Exception as e:
            logger.error(f"ERROR [KeywordInterrupter] Startup failed: {e}")

    
    async def _handle_audio_frame(self, frame: AudioRawFrame, direction: FrameDirection) -> None:
        """
        LIGHTWEIGHT SNIFFER: Just queue raw bytes. 
        """
        # Always log first few frames to confirm audio is flowing
        if self._frame_count < 3:
            logger.info(f"AUDIO [KeywordInterrupter] Received audio frame #{self._frame_count}: {len(frame.audio)} bytes")
            self._frame_count += 1
        
        # 1. CHECK RUNNING: Only queue if the background consumer is alive.
        if not self._running:
            return

        # 2. REMOVE MODEL CHECK: Don't check _oww_model here. 
        #    The background thread handles the model. We just provide the data.
        try:
            # 3. PUSH RAW BYTES: Fast and non-blocking.
            self._audio_queue.put_nowait(frame.audio)
        except:
            # If queue is full, drop the frame silently to preserve pipeline speed.
            if KEYWORD_DEBUG_LOGGING:
                logger.debug("QUEUE [KeywordInterrupter] Audio queue full, dropping frame")
                
    def _detection_loop(self) -> None:
        """
        Background thread loop for wake word detection.
        Now handles ALL heavy audio processing (resampling/normalization).
        
        This method queues audio for background processing, allowing
        simultaneous TTS output and wake word detection.
        
        The audio is:
            1. Converted from bytes to float32 numpy array
            2. Resampled from input rate to 16kHz if needed
            3. Buffered to meet 1280-sample chunk requirement
            4. Queued for background OpenWakeWord detection
        
        Args:
            frame: The AudioRawFrame containing audio data
            direction: The frame direction
        """

        logger.debug("LOOP [KeywordInterrupter] Detection loop started")
        
        while self._running:
            try:
                # 1. Get raw audio bytes from queue (blocking wait is fine here)
                #    Timeout allows checking self._running periodically
                try:
                    audio_bytes = self._audio_queue.get(timeout=0.1)
                except:
                    continue # Empty queue, loop back
                
                # 2. HEAVY LIFTING STARTS HERE (Off the main thread)
                
                # Convert bytes -> Int16
                audio_int16 = np.frombuffer(audio_bytes, dtype=np.int16)
                
                # Convert -> Float32 normalized to [-1.0, 1.0]
                audio_float32 = audio_int16.astype(np.float32) / 32768.0
                
                # Resample if necessary (OpenWakeWord requires 16kHz)
                if self._input_sample_rate != OWW_SAMPLE_RATE:
                    # We can call the helper here because we are in a thread
                    # (Note: make sure _resample_audio is thread-safe, usually it is)
                    audio_float32 = self._resample_audio(
                        audio_float32,
                        self._input_sample_rate,
                        OWW_SAMPLE_RATE
                    )
                
                # Add to buffer
                self._audio_buffer = np.concatenate([self._audio_buffer, audio_float32])
                
                # Extract complete chunks and run detection
                while len(self._audio_buffer) >= OWW_CHUNK_SIZE:
                    chunk = self._audio_buffer[:OWW_CHUNK_SIZE]
                    self._audio_buffer = self._audio_buffer[OWW_CHUNK_SIZE:]
                    
                    # Run actual model inference
                    self._run_detection(chunk)
                
            except Exception as e:
                logger.error(f"ERROR [KeywordInterrupter] Detection loop error: {e}")
                
        logger.debug("LOOP [KeywordInterrupter] Detection loop ended")

    async def _handle_stop_frame(self, frame: StopFrame, direction: FrameDirection) -> None:
        """
        Handle StopFrame to cleanup resources.
        
        Args:
            frame: The StopFrame instance
            direction: The frame direction
        """
        logger.debug("STOP [KeywordInterrupter] Pipeline stopped")
        
        # Stop background detection thread
        self._stop_background_detection()
        
        # Clear audio buffer
        self._audio_buffer = np.array([], dtype=np.float32)
    
    # -------------------------------------------------------------------------
    # Audio Processing Helpers
    # -------------------------------------------------------------------------
    
    def _resample_audio(
        self,
        audio: np.ndarray,
        from_rate: int,
        to_rate: int
    ) -> np.ndarray:
        """
        Resample audio from one sample rate to another.
        
        Uses scipy.signal.resample for high-quality resampling.
        
        Args:
            audio: Audio samples as float32 numpy array
            from_rate: Source sample rate
            to_rate: Target sample rate
        
        Returns:
            Resampled audio as float32 numpy array
        """
        if from_rate == to_rate:
            return audio
        
        # Calculate number of samples in output
        num_samples = int(len(audio) * to_rate / from_rate)
        
        # Resample using scipy
        resampled = scipy_signal.resample(audio, num_samples)
        
        if KEYWORD_DEBUG_LOGGING:
            logger.debug(
                f"RESAMPLE [KeywordInterrupter] Resampled: "
                f"{len(audio)} samples @ {from_rate}Hz -> "
                f"{len(resampled)} samples @ {to_rate}Hz"
            )
        
        return resampled.astype(np.float32)
    
    # -------------------------------------------------------------------------
    # Public API
    # -------------------------------------------------------------------------
    
    @property
    def enabled(self) -> bool:
        """Whether the processor is enabled."""
        return self._enabled
    
    @enabled.setter
    def enabled(self, value: bool) -> None:
        """Enable or disable the processor."""
        self._enabled = value
        logger.info(f"CONFIG [KeywordInterrupter] {'ENABLED' if value else 'DISABLED'}")
    
    @property
    def detected_keywords(self) -> Set[str]:
        """Set of keywords detected in the current session."""
        return self._detected_keywords.copy()
    
    def reset_detection_state(self) -> None:
        """Reset detection state (clear detected keywords and cooldown)."""
        self._detected_keywords.clear()
        self._last_detection_time = 0.0
        self._audio_buffer = np.array([], dtype=np.float32)
        logger.debug("RESET [KeywordInterrupter] Detection state reset")
    
    def get_detection_stats(self) -> dict:
        """
        Get detection statistics for monitoring.
        
        Returns:
            Dictionary with detection statistics
        """
        return {
            "enabled": self._enabled,
            "threshold": self._threshold,
            "keywords": self._keywords,
            "model_paths": self._model_paths,
            "detected_keywords": list(self._detected_keywords),
            "last_detection_time": self._last_detection_time,
            "buffer_size": len(self._audio_buffer),
            "queue_size": self._audio_queue.qsize(),
            "running": self._running,
        }
