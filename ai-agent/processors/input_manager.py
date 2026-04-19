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
    - STT transcription routing to chat history and LLM context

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

STT Transcription Routing:
    When STT produces a transcription (VOICE mode):
    - TranscriptionFrame is pushed to LLM context via user_aggregator
    - Transcription is published to chat history for UI display
    - Both routes ensure consistent conversation visibility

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
    # 🟢 ADDED: Import VAD frames so isinstance check works
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
    LLMFullResponseStartFrame,
    LLMFullResponseEndFrame,
    LLMConfigureOutputFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor


# =============================================================================
# Enums and Data Classes
# =============================================================================
class InputMode(Enum):
    """Input mode types for routing decisions.
    
    Attributes:
        IDLE: No active input.
        VOICE: Voice input from STT, routes through TTS.
        TEXT: Text input from chat, bypasses TTS.
        BOTH: Simultaneous voice and text input.
    """
    IDLE = auto()
    VOICE = auto()
    TEXT = auto()
    BOTH = auto()  # Simultaneous voice and text


class InputPriority(Enum):
    """Input priority levels for queue ordering.
    
    Attributes:
        LOW: Background processing.
        NORMAL: Standard user input.
        HIGH: Prioritized input (e.g., text with priority boost).
        URGENT: Immediate processing required.
    """
    LOW = 0
    NORMAL = 1
    HIGH = 2
    URGENT = 3


@dataclass
class InputItem:
    """Represents a single input item for queue processing.
    
    Attributes:
        text: The input text content.
        mode: Input mode (VOICE or TEXT).
        user_id: Identifier for the user.
        timestamp: Unix timestamp of input.
        priority: Queue priority level.
        message_id: Unique message identifier.
        metadata: Additional metadata dict.
    """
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
    """Current input state for tracking and coordination.
    
    Attributes:
        mode: Current input mode (IDLE, VOICE, TEXT, BOTH).
        current_user_id: ID of the current user.
        voice_active: Whether voice input is active.
        text_active: Whether text input is active.
        llm_processing: Whether LLM is processing a request.
        last_input_time: Timestamp of last input.
        queue_size: Number of items in queue.
    """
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
    """Manages concurrent voice and text input streams with output routing.
    
    Coordinates input from voice (STT) and text (chat) sources, ensuring proper
    output routing based on input mode:
    - VOICE input: Routes through TTS for speech synthesis
    - TEXT input: Bypasses TTS, sends directly to chat history
    
    Attributes:
        _input_queue: Priority queue for input items.
        _state: Current input state tracking.
        _lock: Async lock for thread-safe operations.
        _speaking_state: Shared dict for TTS coordination (input_mode key).
        _pipeline_started: Event signaling pipeline readiness.
    
    Example:
        >>> manager = InputManager(transport, speaking_state={"is_speaking": False})
        >>> await manager.receive_text("Hello", "user123")  # Text mode
    """

    def __init__(
        self,
        transport=None,
        voice_timeout_secs: float = 2.0,
        text_priority_boost: bool = True,
        text_barge_in_enabled: bool = True,
        text_interruption_keywords: Optional[List[str]] = None,
        speaking_state: Optional[dict] = None,
        **kwargs
    ):
        """Initialize the InputManager.
        
        Args:
            transport: Transport for publishing state updates via LiveKit.
            voice_timeout_secs: Seconds to wait after voice stops before processing.
            text_priority_boost: Whether text input gets HIGH priority.
            text_barge_in_enabled: Whether text can interrupt ongoing speech.
            text_interruption_keywords: Keywords that trigger barge-in.
            speaking_state: Shared state dict for TTS coordination. Must contain
                'input_mode' key set by this manager ('voice' or 'text').
            **kwargs: Additional arguments passed to FrameProcessor.
        """
        super().__init__(**kwargs)
        
        # Configuration
        self._transport = transport
        self._voice_timeout_secs = voice_timeout_secs
        self._text_priority_boost = text_priority_boost
        self._text_barge_in_enabled = text_barge_in_enabled
        self._text_interruption_keywords = text_interruption_keywords if text_interruption_keywords else []
        
        # Shared state for TTS coordination
        self._speaking_state = speaking_state if speaking_state != None else {}
        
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
            # CRITICAL ORDERING: Clear the event BEFORE propagating StartFrame.
            # This prevents a race condition where:
            # 1. _pipeline_started is already set from a previous session
            # 2. A queued text input starts processing immediately
            # 3. LLMUserAggregator hasn't processed the new StartFrame yet
            # By clearing first, we ensure all queue processing waits until
            # the new StartFrame has fully propagated to all downstream processors.
            self._pipeline_started.clear()
            logger.info("🚦 [InputManager] StartFrame received - clearing pipeline_started, propagating downstream")
            
            # IMPORTANT: In Pipecat 0.0.101, super().process_frame() only handles
            # internal state (sets _started=True, etc.) but does NOT propagate the
            # frame to the next processor. Frame propagation requires push_frame().
            # We must call BOTH:
            # 1. super().process_frame() - to set internal _started state on THIS processor
            # 2. push_frame() - to actually propagate the frame to downstream processors
            await super().process_frame(frame, direction)
            
            # Propagate StartFrame to all downstream processors (TransportMonitor,
            # LLMUserAggregator, etc.). Since StartFrame is a SystemFrame, it is
            # processed immediately by each processor's input task handler.
            # push_frame() enqueues it in the next processor's input queue.
            await self.push_frame(frame, direction)
            
            # Yield control to the event loop to allow downstream processors
            # to dequeue and process StartFrame from their input queues.
            # Each processor runs in its own asyncio task, so we need to yield
            # multiple times to allow the frame to propagate through the chain:
            # InputManager → TransportMonitor → user_aggregator → llm → tts → ...
            # Each yield allows one processor to run its dequeue loop iteration.
            # The pipeline has ~7 processors after InputManager, so 15 yields
            # provides a safety margin without introducing a fixed time delay.
            for _ in range(15):
                await asyncio.sleep(0)
            
            # Now that StartFrame has been enqueued and downstream processors
            # have had a chance to process it, enable queue processing.
            logger.info("🚦 [InputManager] StartFrame propagated - pipeline ready for input")
            self._pipeline_started.set()
            return  # Early return - frame already propagated via push_frame() above
        
        elif isinstance(frame, (StopFrame, EndFrame)):
            logger.info("🛑 [InputManager] StopFrame/EndFrame received - disabling queue processing")
            self._pipeline_started.clear()

        # Handle voice input start
        # CONSUMED: InputManager buffers voice state; _process_input() creates
        # fresh UserStartedSpeakingFrame when the managed path fires.
        # 🟢 UPDATED: Check for VAD frame type too
        elif isinstance(frame, (UserStartedSpeakingFrame, VADUserStartedSpeakingFrame)):
            await self._handle_voice_start()
            return  # Block Path A: do NOT propagate to user_aggregator
        
        # Handle voice transcription
        # CONSUMED: Text is buffered; _process_input() creates a fresh
        # TranscriptionFrame after the voice timeout fires.
        elif isinstance(frame, TranscriptionFrame):
            await self._handle_transcription(frame)
            return  # Block Path A: do NOT propagate to user_aggregator
        
        # Handle voice input end
        # CONSUMED: InputManager tracks end-of-speech; _process_input() creates
        # fresh UserStoppedSpeakingFrame when the managed path fires.
        # 🟢 UPDATED: Check for VAD frame type too
        elif isinstance(frame, (UserStoppedSpeakingFrame, VADUserStoppedSpeakingFrame)):
            await self._handle_voice_end()
            return  # Block Path A: do NOT propagate to user_aggregator
        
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
        
        # IMPORTANT: In Pipecat 0.0.101, super().process_frame() only handles
        # internal state but does NOT propagate frames downstream.
        # We must call super().process_frame() for internal state AND push_frame()
        # for actual downstream propagation.
        await super().process_frame(frame, direction)  # Handle internal state
        await self.push_frame(frame, direction)         # Propagate to next processor

    async def _handle_voice_start(self) -> None:
        """Handle voice input start from STT.
        
        Called when UserStartedSpeakingFrame is received from STT.
        Initializes voice buffer and updates input mode state.
        """
        async with self._lock:
            self._state.voice_active = True
            self._voice_buffer = ""
            
            if self._state.text_active:
                self._state.mode = InputMode.BOTH
            else:
                self._state.mode = InputMode.VOICE
            
            await self._notify_state_change()
            logger.info("🎤 [InputManager] Voice input started - buffering STT transcription")

    async def _handle_transcription(self, frame: TranscriptionFrame) -> None:
        """Handle transcription frame from STT.
        
        Buffers incoming transcription text from STT service. Multiple
        TranscriptionFrames may arrive during a single utterance.
        
        If voice has already stopped (VAD end-of-speech arrived before STT
        finished), starts/restarts the timeout timer to prevent the buffer
        from being stranded indefinitely ("Dead System" race condition).
        
        Args:
            frame: The TranscriptionFrame containing STT output.
        """
        async with self._lock:
            self._voice_buffer += frame.text
            self._current_voice_user = frame.user_id
            
            # Cancel any pending voice timer (new transcription extends utterance)
            if self._voice_timer and not self._voice_timer.done():
                self._voice_timer.cancel()
            
            # If voice already stopped (VAD fired before STT returned),
            # start the timeout timer now to drain the buffer.
            # Without this, text would be stranded forever when
            # TranscriptionFrame arrives after UserStoppedSpeakingFrame.
            if not self._state.voice_active and self._voice_buffer.strip():
                self._voice_timer = asyncio.create_task(
                    self._voice_timeout_handler()
                )
                logger.debug(f"⏱️ [InputManager] Transcription arrived after voice end - timer started ({self._voice_timeout_secs}s)")
            
            logger.info(f"📝 [InputManager] STT transcription buffered: {frame.text[:200]}...")

    async def _handle_voice_end(self) -> None:
        """Handle voice input end from STT.
        
        Called when UserStoppedSpeakingFrame is received from STT.
        Starts a timer to allow for additional transcription before processing.
        """
        async with self._lock:
            self._state.voice_active = False
            
            # Start timer to process voice input after timeout
            # This allows for multi-part transcriptions to be combined
            if self._voice_buffer.strip():
                self._voice_timer = asyncio.create_task(
                    self._voice_timeout_handler()
                )
                logger.debug(f"⏱️ [InputManager] Voice timeout timer started ({self._voice_timeout_secs}s)")
            
            if self._state.text_active:
                self._state.mode = InputMode.TEXT
            else:
                self._state.mode = InputMode.IDLE
            
            await self._notify_state_change()
            logger.info("🎤 [InputManager] Voice input ended - waiting for timeout")

    async def _voice_timeout_handler(self) -> None:
        """Handle voice timeout - process accumulated voice input.
        
        Called after voice timeout expires. Creates an InputItem from
        the buffered transcription and queues it for LLM processing.
        The transcription will be routed to both LLM context and chat history.
        """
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
                
                logger.info(f"🎤 [InputManager] Voice input queued for LLM: {item.text[:200]}...")
                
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
        """Receive text input from external source (e.g., LiveKit data channel).
        
        Queues text for processing through the LLM pipeline. Text input is
        handled differently from voice input:
        - TEXT mode bypass: Responses skip TTS synthesis, go directly to chat
        - Text is already visible in chat (sent by frontend via data channel)
        - No need to publish user text to chat history (frontend handles this)
        
        Args:
            text: The text message content.
            user_id: ID of the user sending the message.
            message_id: Optional client-side message ID for tracking.
            metadata: Optional metadata dict (timestamp, source, etc.).
        
        Returns:
            The assigned message ID for tracking.
        
        Note:
            Sets speaking_state['input_mode'] = 'text' to signal TTS bypass.
            LLMConfigureOutputFrame with skip_tts=True is pushed during processing.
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
            
            logger.info(f"💬 [InputManager] Text input queued (TTS bypass): {text[:200]}... (id: {item.message_id})")
            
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
                # ⚡ FIX: Removed 100ms polling anti-pattern. `get()` natively yields to the 
                # Event Loop and wakes instantly, saving up to 100ms of TTFB latency.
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
        """Process a single input item and push frames to the pipeline.
        
        Routes input to both LLM context and chat history based on mode:
        - TEXT mode: Sets input_mode='text', bypasses TTS synthesis.
          Text input is already visible in chat (sent by frontend).
        - VOICE mode: Sets input_mode='voice', routes through TTS.
          STT transcription is published to chat history for visibility.
        
        Args:
            item: The input item containing text, mode, and metadata.
        
        Note:
            Sets speaking_state['input_mode'] for TTS coordination and pushes
            LLMConfigureOutputFrame to signal output mode to the LLM.
            For VOICE mode, also publishes transcription to chat history.
        """
        # Wait for pipeline to be ready (StartFrame propagated)
        if not self._pipeline_started.is_set():
            logger.warning(f"⏳ [InputManager] Pipeline not ready, waiting for StartFrame")
            await self._pipeline_started.wait()
        
        logger.info(f"🔄 [InputManager] Processing: {item.text[:200]}... (mode: {item.mode.name})")
        
        # Set output mode via shared state (for TTS coordination)
        # TEXT mode: skip_tts=True (responses go to chat only)
        # VOICE mode: skip_tts=False (responses go through TTS)
        skip_tts = (item.mode == InputMode.TEXT)
        if self._speaking_state != None:
            self._speaking_state["input_mode"] = "text" if skip_tts else "voice"
            logger.debug(f"🎯 [InputManager] Set input_mode: {self._speaking_state['input_mode']}")
        
        # Push LLMConfigureOutputFrame to signal output mode to downstream processors
        await self.push_frame(LLMConfigureOutputFrame(skip_tts=skip_tts), FrameDirection.DOWNSTREAM)
        
        # Yield to allow LLMConfigureOutputFrame to be processed before user input
        for _ in range(5):
            await asyncio.sleep(0)
        
        # Build frames for pipeline
        frames = []

        # Barge-in: Add InterruptionFrame if keyword detected
        # ⚡ FIX: Apply keyword interruption to TEXT mode as well, since upstream 
        # KeywordInterrupter only handles raw audio streams.
        if self._text_barge_in_enabled:
            text_lower = item.text.lower()
            if any(k.lower() in text_lower for k in self._text_interruption_keywords):
                frames.append(InterruptionFrame())
                logger.info(f"🛑 [InputManager] Barge-in keyword detected in {item.mode.name} input")

        # Standard input frames for LLM context
        frames.extend([
            UserStartedSpeakingFrame(),
            TranscriptionFrame(user_id=item.user_id, timestamp=str(item.timestamp * 1000), text=item.text),
            UserStoppedSpeakingFrame(),
        ])
        
        # Push frames to pipeline for LLM processing
        for frame in frames:
            await self.push_frame(frame, FrameDirection.DOWNSTREAM)
        
        logger.debug(f"✅ [InputManager] Pushed {len(frames)} frames to LLM context (mode: {item.mode.name})")
        
        # Route STT transcription to chat history for VOICE mode
        # TEXT mode inputs are already visible in chat (sent by frontend via data channel)
        if item.mode == InputMode.VOICE:
            await self._publish_user_transcription(item)
            logger.debug(f"📤 [InputManager] Published voice transcription to chat history")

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

    async def _publish_user_transcription(self, item: InputItem) -> None:
        """Publish user voice transcription to chat history.
        
        This method publishes STT transcription output to the chat history
        via the LiveKit data channel, ensuring voice input is visible in
        the chat UI alongside text messages.
        
        Args:
            item: The input item containing the transcribed text and metadata.
        
        Note:
            Only called for VOICE mode inputs. TEXT mode inputs are already
            visible in chat (sent by frontend via data channel).
            Uses the same message format as TextOutputService for consistency.
        """
        if not item.text or not item.text.strip():
            logger.debug("🔇 [InputManager] Empty transcription, skipping chat publish")
            return
        
        transcription_text = item.text.strip()
        logger.info(f"📤 [InputManager] Publishing voice transcription to chat: {transcription_text[:200]}...")
        
        # Build chat message payload matching TextOutputService format
        payload = json.dumps({
            "type": "chat_message",
            "messageId": item.message_id,
            "timestamp": item.timestamp * 1000,
            "sender": "user",
            "text": transcription_text,
            "metadata": {
                "source": "stt_transcription",
                "inputMode": "voice",
                "userId": item.user_id,
            }
        })
        
        # Diagnostic logging for transport state
        logger.debug(f"🔍 [InputManager] Transport state: transport={self._transport != None}, "
                    f"has_client={hasattr(self._transport, '_client') if self._transport else False}, "
                    f"client={self._transport._client != None if hasattr(self._transport, '_client') and self._transport._client else False}, "
                    f"room={self._transport._client.room != None if hasattr(self._transport, '_client') and self._transport._client and hasattr(self._transport._client, 'room') else False}")
        
        try:
            if (hasattr(self._transport, "_client") and 
                self._transport._client and 
                self._transport._client.room):
                await self._transport._client.room.local_participant.publish_data(
                    payload.encode('utf-8'),
                    reliable=True
                )
                logger.info(f"✅ [InputManager] Voice transcription published to chat history")
            else:
                logger.warning(f"⚠️ [InputManager] Cannot publish transcription - transport not available "
                              f"(transport={self._transport != None}, "
                              f"has_client={hasattr(self._transport, '_client') if self._transport else False})")
        except Exception as e:
            logger.warning(f"⚠️ [InputManager] Failed to publish transcription to chat: {e}")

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