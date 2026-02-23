"""
Input Manager Module for Univox Voice Agent

This module provides concurrency management for simultaneous voice and text input,
ensuring the single LLM instance responds appropriately without conflicts or
duplicate responses.

Features:
    - Input mode detection (voice vs text)
    - Input queuing and prioritization
    - Race condition prevention between audio STT and text message injections
    - Conversation context coherence management
    - Visual feedback coordination
    - Configurable Text Barge-In (interrupt voice with text)

Architecture:
    The InputManager acts as a central coordinator between:
    - Audio input stream (via STT)
    - Text input stream (via LiveKit data channel)
    - LLM processing (single instance)
    - Response output (TTS and text chat)

Input Handling Strategy:
    1. Voice input has priority when actively speaking
    2. Text input can interrupt voice input (barge-in)
    3. Simultaneous inputs are queued and processed sequentially
    4. Context is maintained across input mode switches

"""

# =============================================================================
# Standard Library Imports
# =============================================================================
import asyncio
import json
import time
from enum import Enum, auto
from typing import Optional, Dict, Any, Callable, List
from dataclasses import dataclass, field

# =============================================================================
# Third-Party Imports
# =============================================================================
from loguru import logger

# =============================================================================
# Pipecat Framework Imports
# =============================================================================
from pipecat.frames.frames import (
    Frame,
    StartFrame,
    StopFrame,
    EndFrame,
    InterruptionFrame,
    TextFrame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    LLMFullResponseStartFrame,
    LLMFullResponseEndFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor


# =============================================================================
# Enums and Data Classes
# =============================================================================
class InputMode(Enum):
    """Input mode types."""
    IDLE = auto()
    VOICE = auto()
    TEXT = auto()
    BOTH = auto()  # Simultaneous voice and text


class InputPriority(Enum):
    """Input priority levels."""
    LOW = 0
    NORMAL = 1
    HIGH = 2
    URGENT = 3


@dataclass
class InputItem:
    """Represents a single input item."""
    text: str
    mode: InputMode
    user_id: str
    timestamp: float
    priority: InputPriority = InputPriority.NORMAL
    message_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def __post_init__(self):
        if not self.message_id:
            self.message_id = f"{int(self.timestamp * 1000)}-{id(self):x}"


@dataclass
class InputState:
    """Current input state."""
    mode: InputMode = InputMode.IDLE
    current_user_id: Optional[str] = None
    voice_active: bool = False
    text_active: bool = False
    llm_processing: bool = False
    last_input_time: float = 0.0
    queue_size: int = 0


# =============================================================================
# Input Manager Class
# =============================================================================
class InputManager(FrameProcessor):
    """
    Manages concurrent voice and text input streams.
    
    This class ensures:
    - No duplicate responses from simultaneous inputs
    - Proper queuing and prioritization
    - Context coherence across input modes
    - Clear visual feedback to users
    
    Attributes:
        _input_queue: Priority queue for input items
        _state: Current input state
        _lock: Async lock for thread-safe operations
        _callbacks: Registered state change callbacks
        _voice_buffer: Buffer for accumulating voice transcription
        _current_voice_user: Current voice input user
    """

    def __init__(
        self,
        transport=None,
        voice_timeout_secs: float = 2.0,
        text_priority_boost: bool = True,
        text_barge_in_enabled: bool = True,
        text_interruption_keywords: Optional[List[str]] = None, # <--- NEW PARAMETER
        **kwargs
    ):
        """
        Initialize the InputManager.
        
        Args:
            transport: Optional transport for publishing state updates
            voice_timeout_secs: Seconds to wait after voice stops before processing
            text_priority_boost: Whether text input gets priority over voice
            text_barge_in_enabled: Whether text input should interrupt ongoing speech
            text_interruption_keywords: List of keywords that trigger interruption
            **kwargs: Additional arguments passed to FrameProcessor
        """
        super().__init__(**kwargs)
        
        # Configuration
        self._transport = transport
        self._voice_timeout_secs = voice_timeout_secs
        self._text_priority_boost = text_priority_boost
        self._text_barge_in_enabled = text_barge_in_enabled
        self._text_interruption_keywords = text_interruption_keywords if text_interruption_keywords else []
        
        # State management
        self._state = InputState()
        self._lock = asyncio.Lock()
        self._input_queue: asyncio.PriorityQueue = asyncio.PriorityQueue()
        self._callbacks: list[Callable] = []
        
        # Pipeline synchronization
        self._pipeline_started = asyncio.Event()
        
        # Voice handling
        self._voice_buffer = ""
        self._current_voice_user: Optional[str] = None
        self._voice_timer: Optional[asyncio.Task] = None
        
        # Text handling
        self._pending_text: Optional[InputItem] = None
        
        # Processing state
        self._processing_task: Optional[asyncio.Task] = None
        self._shutdown_flag = False
        
        logger.info(
            f"🎛️ [InputManager] Initialized | "
            f"Barge-In: {self._text_barge_in_enabled} | "
            f"Keywords: {self._text_interruption_keywords}"
        )

    # -------------------------------------------------------------------------
    # Frame Processing
    # -------------------------------------------------------------------------
    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        """
        Process incoming frames.
        
        Args:
            frame: The incoming frame
            direction: Frame direction in pipeline
        """
        # Handle Pipeline Lifecycle
        # CRITICAL: Propagate StartFrame BEFORE setting _pipeline_started
        # This ensures downstream processors (like LLMUserAggregator) receive
        # StartFrame before we start pushing new frames from the queue.
        if isinstance(frame, StartFrame):
            # CRITICAL: Clear the event first to prevent race conditions
            # where old _pipeline_started state allows processing before
            # the new StartFrame has propagated to all downstream processors
            self._pipeline_started.clear()
            
            # First propagate to downstream processors
            await super().process_frame(frame, direction)
            
            # Add a delay to allow the StartFrame to fully propagate through
            # the entire pipeline before enabling queue processing.
            # This is critical: LLMUserAggregator must receive StartFrame
            # before we push UserStartedSpeakingFrame from the queue.
            # 500ms ensures all processors have processed the StartFrame.
            await asyncio.sleep(0.5)  # 500ms delay for full pipeline propagation
            
            # THEN enable queue processing
            logger.info("🚦 [InputManager] StartFrame propagated - pipeline ready")
            self._pipeline_started.set()
            return  # Early return to avoid double propagation
        
        elif isinstance(frame, (StopFrame, EndFrame)):
            logger.info("🛑 [InputManager] StopFrame received - disabling queue processing")
            self._pipeline_started.clear()

        # Handle voice input start
        elif isinstance(frame, UserStartedSpeakingFrame):
            await self._handle_voice_start()
        
        # Handle voice transcription
        elif isinstance(frame, TranscriptionFrame):
            await self._handle_transcription(frame)
        
        # Handle voice input end
        elif isinstance(frame, UserStoppedSpeakingFrame):
            await self._handle_voice_end()
        
        # Handle LLM response start
        elif isinstance(frame, LLMFullResponseStartFrame):
            async with self._lock:
                self._state.llm_processing = True
                await self._notify_state_change()
        
        # Handle LLM response end
        elif isinstance(frame, LLMFullResponseEndFrame):
            async with self._lock:
                self._state.llm_processing = False
                await self._notify_state_change()
                # Process next item in queue
                if not self._processing_task or self._processing_task.done():
                    self._processing_task = asyncio.create_task(self._process_queue())
        
        # Always propagate frame downstream
        await super().process_frame(frame, direction)

    async def _handle_voice_start(self) -> None:
        """Handle voice input start."""
        async with self._lock:
            self._state.voice_active = True
            self._voice_buffer = ""
            
            if self._state.text_active:
                self._state.mode = InputMode.BOTH
            else:
                self._state.mode = InputMode.VOICE
            
            await self._notify_state_change()
            logger.debug("🎤 [InputManager] Voice input started")

    async def _handle_transcription(self, frame: TranscriptionFrame) -> None:
        """Handle transcription frame from STT."""
        async with self._lock:
            self._voice_buffer += frame.text
            self._current_voice_user = frame.user_id
            
            # Cancel any pending voice timer
            if self._voice_timer and not self._voice_timer.done():
                self._voice_timer.cancel()
            
            logger.debug(f"📝 [InputManager] Voice transcription: {frame.text[:30]}...")

    async def _handle_voice_end(self) -> None:
        """Handle voice input end with timeout."""
        async with self._lock:
            self._state.voice_active = False
            
            # Start timer to process voice input after timeout
            if self._voice_buffer.strip():
                self._voice_timer = asyncio.create_task(
                    self._voice_timeout_handler()
                )
            
            if self._state.text_active:
                self._state.mode = InputMode.TEXT
            else:
                self._state.mode = InputMode.IDLE
            
            await self._notify_state_change()
            logger.debug("🎤 [InputManager] Voice input ended")

    async def _voice_timeout_handler(self) -> None:
        """Handle voice timeout - process accumulated voice input."""
        await asyncio.sleep(self._voice_timeout_secs)
        
        async with self._lock:
            if self._voice_buffer.strip():
                item = InputItem(
                    text=self._voice_buffer.strip(),
                    mode=InputMode.VOICE,
                    user_id=self._current_voice_user or "user",
                    timestamp=time.time(),
                    priority=InputPriority.NORMAL,
                )
                
                await self._input_queue.put((item.priority.value, time.time(), item))
                self._voice_buffer = ""
                
                logger.info(f"🎤 [InputManager] Voice input queued: {item.text[:50]}...")
                
                # Start processing if not already running
                if not self._state.llm_processing:
                    if not self._processing_task or self._processing_task.done():
                        self._processing_task = asyncio.create_task(
                            self._process_queue()
                        )

    # -------------------------------------------------------------------------
    # Text Input Handling
    # -------------------------------------------------------------------------
    async def receive_text(
        self,
        text: str,
        user_id: str,
        message_id: str = "",
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        Receive text input from external source (e.g., LiveKit data channel).
        
        Args:
            text: The text message
            user_id: ID of the user sending the message
            message_id: Optional message ID
            metadata: Optional metadata
            
        Returns:
            The assigned message ID
        """
        async with self._lock:
            priority = InputPriority.HIGH if self._text_priority_boost else InputPriority.NORMAL
            
            item = InputItem(
                text=text.strip(),
                mode=InputMode.TEXT,
                user_id=user_id,
                timestamp=time.time(),
                priority=priority,
                message_id=message_id or f"{int(time.time() * 1000)}-{id(text):x}",
                metadata=metadata or {},
            )
            
            await self._input_queue.put((item.priority.value, time.time(), item))
            
            self._state.text_active = True
            if self._state.voice_active:
                self._state.mode = InputMode.BOTH
            else:
                self._state.mode = InputMode.TEXT
            
            await self._notify_state_change()
            
            logger.info(f"💬 [InputManager] Text input queued: {text[:50]}... (id: {item.message_id})")
            
            # Start processing if not already running
            if not self._state.llm_processing:
                if not self._processing_task or self._processing_task.done():
                    self._processing_task = asyncio.create_task(
                        self._process_queue()
                    )
            
            return item.message_id

    # -------------------------------------------------------------------------
    # Queue Processing
    # -------------------------------------------------------------------------
    async def _process_queue(self) -> None:
        """Process items from the input queue."""
        while not self._shutdown_flag:
            try:
                # 1. WAIT FOR PIPELINE START
                await self._pipeline_started.wait()

                # 2. WAIT FOR QUEUE ITEM
                if self._input_queue.empty():
                    await asyncio.sleep(0.1)
                    continue

                _, _, item = await self._input_queue.get()
                
                async with self._lock:
                    self._state.current_user_id = item.user_id
                    self._state.llm_processing = True
                    self._state.last_input_time = time.time()
                    await self._notify_state_change()
                
                # Process the input
                await self._process_input(item)
                
                self._input_queue.task_done()
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"❌ [InputManager] Error processing queue: {e}")
                await asyncio.sleep(1.0)
        
        async with self._lock:
            self._state.llm_processing = False
            self._state.mode = InputMode.IDLE if self._input_queue.empty() else self._state.mode
            await self._notify_state_change()

    async def _process_input(self, item: InputItem) -> None:
        """
        Process a single input item and push frames to the pipeline.
        
        CRITICAL: Text inputs should NOT send InterruptionFrame by default.
        InterruptionFrame is only appropriate when:
        1. TTS is actively playing audio AND
        2. User wants to interrupt with voice-like urgency
        
        Text inputs flow cleanly through the pipeline without disrupting TTS,
        allowing the natural LLM response cycle to complete.
        
        Args:
            item: The input item to process
        """
        # SAFETY CHECK: Ensure pipeline is ready before processing
        if not self._pipeline_started.is_set():
            logger.warning(f"⏳ [InputManager] Pipeline not ready, waiting for StartFrame...")
            await self._pipeline_started.wait()
            # Add a delay after waiting to ensure full propagation
            # This ensures LLMUserAggregator has processed StartFrame
            await asyncio.sleep(0.2)
        
        logger.info(f"🔄 [InputManager] Processing input: {item.text[:50]}... (mode: {item.mode.name})")
        
        # Create frames for pipeline
        frames = []

        # =========================================================================
        # BARGE-IN LOGIC (VOICE ONLY)
        # =========================================================================
        # InterruptionFrame should ONLY be sent for VOICE inputs that need to
        # interrupt ongoing TTS. Text inputs should flow cleanly without disruption.
        #
        # Rationale:
        # - Text inputs are deliberate and don't need "urgency" handling
        # - Sending InterruptionFrame for text causes TTS cancellation errors
        # - The LLM will naturally process the text and generate a new response
        # =========================================================================
        
        should_interrupt = False
        
        if item.mode == InputMode.VOICE:
            # Voice input: Check if barge-in is enabled and keywords match
            text_content_lower = item.text.lower()
            contains_keyword = False
            
            if self._text_interruption_keywords:
                contains_keyword = any(k.lower() in text_content_lower for k in self._text_interruption_keywords)
            
            # Interrupt if: enabled AND (keywords match OR urgent priority)
            should_interrupt = self._text_barge_in_enabled and contains_keyword
            
            if item.priority == InputPriority.URGENT:
                should_interrupt = True
        
        # Only add InterruptionFrame if we should interrupt AND TTS is likely playing
        # Note: We check should_interrupt for voice, but for text we skip entirely
        if should_interrupt:
            frames.append(InterruptionFrame())
            logger.debug(f"🛑 [InputManager] InterruptionFrame added for voice barge-in")

        # Create the standard input frames
        frames.extend([
            UserStartedSpeakingFrame(),
            TranscriptionFrame(
                user_id=item.user_id,
                timestamp=str(item.timestamp * 1000),
                text=item.text,
            ),
            UserStoppedSpeakingFrame(),
        ])
        
        # Push frames to pipeline
        for frame in frames:
            await self.push_frame(frame, FrameDirection.DOWNSTREAM)
        
        logger.debug(f"✅ [InputManager] Input pushed to pipeline: {item.message_id} (mode: {item.mode.name}, interrupt: {should_interrupt})")

    # -------------------------------------------------------------------------
    # State Management & Cleanup
    # -------------------------------------------------------------------------
    def register_callback(self, callback: Callable[[InputState], None]) -> None:
        """Register a state change callback."""
        self._callbacks.append(callback)

    def unregister_callback(self, callback: Callable[[InputState], None]) -> None:
        """Unregister a state change callback."""
        if callback in self._callbacks:
            self._callbacks.remove(callback)

    async def _notify_state_change(self) -> None:
        """Notify all callbacks of state change."""
        self._state.queue_size = self._input_queue.qsize()
        for callback in self._callbacks:
            try:
                if asyncio.iscoroutinefunction(callback):
                    await callback(self._state)
                else:
                    callback(self._state)
            except Exception as e:
                logger.warning(f"⚠️ [InputManager] Callback error: {e}")
        
        # Publish state update via transport
        if self._transport:
            await self._publish_state_update()

    async def _publish_state_update(self) -> None:
        """Publish state update to clients."""
        payload = json.dumps({
            "type": "input_state_update",
            "timestamp": time.time() * 1000,
            "state": {
                "mode": self._state.mode.name,
                "voiceActive": self._state.voice_active,
                "textActive": self._state.text_active,
                "llmProcessing": self._state.llm_processing,
                "queueSize": self._state.queue_size,
            },
        })
        try:
            if (hasattr(self._transport, "_client") and 
                self._transport._client and 
                self._transport._client.room):
                await self._transport._client.room.local_participant.publish_data(
                    payload.encode('utf-8'),
                    reliable=True
                )
        except Exception as e:
            logger.debug(f"⚠️ [InputManager] Failed to publish state: {e}")

    def get_state(self) -> InputState:
        """Get current input state."""
        return self._state
    
    # -------------------------------------------------------------------------
    # Cleanup
    # -------------------------------------------------------------------------
    async def shutdown(self) -> None:
        """Shutdown the input manager."""
        self._shutdown_flag = True
        if self._voice_timer and not self._voice_timer.done():
            self._voice_timer.cancel()
        if self._processing_task and not self._processing_task.done():
            self._processing_task.cancel()
            try:
                await self._processing_task
            except asyncio.CancelledError:
                pass
        logger.info("🛑 [InputManager] Shutdown complete")