"""
Text Input Service Module for Pipecat

This module provides a text-based input service that receives user text messages,
processes them through the LLM service pipeline, and handles responses flowing
back through the pipeline without bypassing frame lifecycle management.

The TextInputService acts as a bridge between external text input (e.g., chat UI)
and the Pipecat pipeline, ensuring proper frame lifecycle management and
coordination with other services (STT, TTS, LLM).

Features:
    - Text-based input handling (bypassing STT for typed messages)
    - Proper InterruptionFrame lifecycle management
    - Integration with LLM service for text processing
    - Response capture and publishing to chat history
    - No double InterruptionFrame queuing (uses pipeline-based cancellation)
"""

# =============================================================================
# Standard Library Imports
# =============================================================================
import asyncio
import json
import os
import time
from typing import Any, AsyncGenerator, Optional

# =============================================================================
# Third-Party Imports
# =============================================================================
from loguru import logger

# =============================================================================
# Pipecat Framework Imports
# =============================================================================
from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    Frame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMMessagesFrame,
    StartFrame,
    StopFrame,
    TextFrame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.ai_services import AIService

# =============================================================================
# Text Input Service Class
# =============================================================================
class TextInputService(FrameProcessor):
    """
    Text input service for receiving and processing user text messages.
    
    This service receives text input from external sources (e.g., chat UI via
    LiveKit data channel), processes it through the LLM pipeline, and ensures
    proper frame lifecycle management without bypassing the frame queue system.
    
    Unlike STT services that convert audio to text, this service directly
    receives text input and routes it to the LLM service through the pipeline.
    
    Attributes:
        _pending_text: Queue for text messages waiting to be processed.
        _is_processing: Whether currently processing a text message.
        _transport: Optional transport for publishing responses.
    
    Example:
        >>> text_input = TextInputService()
        >>> # In pipeline: transport.input() -> text_input -> llm -> tts -> output
    """

    # -------------------------------------------------------------------------
    # Initialization
    # -------------------------------------------------------------------------
    def __init__(
        self,
        transport=None,
        **kwargs
    ):
        """
        Initialize the TextInput service.
        
        Args:
            transport: Optional transport for publishing responses directly.
            **kwargs: Additional arguments passed to the parent FrameProcessor.
        """
        super().__init__(**kwargs)
        
        # Text processing state
        self._pending_text: asyncio.Queue[str] = asyncio.Queue()
        self._is_processing = False
        self._current_user_id: Optional[str] = None
        self._current_timestamp: Optional[str] = None
        
        # Transport for publishing responses (optional)
        self._transport = transport
        
        logger.info("💬 [TextInput] Service initialized")

    # -------------------------------------------------------------------------
    # Public API for External Text Input
    # -------------------------------------------------------------------------
    async def receive_text(
        self,
        text: str,
        user_id: str = "user",
        timestamp: Optional[str] = None,
        metadata: Optional[dict] = None
    ) -> None:
        """
        Receive text input from an external source (e.g., chat UI).
        
        This method is called when text is received via LiveKit data channel
        or other external input mechanisms. The text is queued for processing
        through the pipeline.
        
        Args:
            text: The text message to process.
            user_id: Identifier for the user sending the message.
            timestamp: Optional timestamp for the message.
            metadata: Optional metadata associated with the message.
        """
        if not text or not text.strip():
            logger.warning("⚠️ [TextInput] Received empty text, ignoring")
            return
        
        logger.info(f"💬 [TextInput] Received text from {user_id}: {text[:50]}...")
        
        # Store context for frame generation
        self._current_user_id = user_id
        self._current_timestamp = timestamp or str(time.time() * 1000)
        
        # Queue the text for processing
        await self._pending_text.put(text.strip())
        
        # Trigger processing if not already running
        if not self._is_processing:
            asyncio.create_task(self._process_pending_text())

    # -------------------------------------------------------------------------
    # Frame Processing
    # -------------------------------------------------------------------------
    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        """
        Process incoming frames from the pipeline.
        
        This method handles:
            - StartFrame: Initialize the service
            - StopFrame/EndFrame: Clean up pending text
            - LLMFullResponseEndFrame: Signal end of LLM response
        
        Args:
            frame: The incoming frame to process.
            direction: The direction of frame flow in the pipeline.
        """
        # Handle pipeline lifecycle frames
        if isinstance(frame, StartFrame):
            await self._handle_start_frame(frame, direction)
        
        elif isinstance(frame, (StopFrame, EndFrame)):
            await self._handle_stop_frame(frame, direction)
        
        # Handle LLM response completion
        elif isinstance(frame, LLMFullResponseEndFrame):
            await self._handle_llm_response_end(frame, direction)
        
        # Handle LLM response start
        elif isinstance(frame, LLMFullResponseStartFrame):
            logger.debug("🤖 [TextInput] LLM response started")
        
        # Always propagate frame downstream
        await super().process_frame(frame, direction)

    async def _handle_start_frame(self, frame: StartFrame, direction: FrameDirection) -> None:
        """
        Handle StartFrame to initialize the pipeline.
        
        Args:
            frame: The StartFrame instance.
            direction: The frame direction.
        """
        logger.info("🎬 [TextInput] Pipeline started")

    async def _handle_stop_frame(self, frame: Frame, direction: FrameDirection) -> None:
        """
        Handle StopFrame/EndFrame to clean up.
        
        Args:
            frame: The StopFrame or EndFrame instance.
            direction: The frame direction.
        """
        logger.info("⏹️ [TextInput] Pipeline stopped, clearing pending text")
        # Clear any pending text
        while not self._pending_text.empty():
            try:
                self._pending_text.get_nowait()
            except asyncio.QueueEmpty:
                break

    async def _handle_llm_response_end(self, frame: LLMFullResponseEndFrame, direction: FrameDirection) -> None:
        """
        Handle LLM response completion.
        
        This signals that the LLM has finished generating a response.
        
        Args:
            frame: The LLMFullResponseEndFrame instance.
            direction: The frame direction.
        """
        logger.debug("✅ [TextInput] LLM response completed")
        self._is_processing = False

    # -------------------------------------------------------------------------
    # Text Processing
    # -------------------------------------------------------------------------
    async def _process_pending_text(self) -> None:
        """
        Process pending text messages from the queue.
        
        This method runs as a background task and processes text messages
        by pushing appropriate frames into the pipeline.
        """
        self._is_processing = True
        
        try:
            while not self._pending_text.empty():
                text = await self._pending_text.get()
                await self._process_text(text)
                self._pending_text.task_done()
        except Exception as e:
            logger.error(f"❌ [TextInput] Error processing text: {e}")
        finally:
            self._is_processing = False

    async def _process_text(self, text: str) -> None:
        """
        Process a single text message through the pipeline.
        
        This method creates and pushes the appropriate frames:
            1. InterruptionFrame - Stop any ongoing TTS (barge-in)
            2. UserStartedSpeakingFrame - Signal start of user input
            3. TranscriptionFrame - The actual text (bypasses STT)
            4. UserStoppedSpeakingFrame - Signal end of user input
        
        Args:
            text: The text message to process.
        """
        logger.info(f"🔄 [TextInput] Processing text: {text[:50]}...")
        
        # Create frames for pipeline processing
        # NOTE: We use TranscriptionFrame to bypass STT and go directly to LLM
        # This is the proper way to inject text into the pipeline
        frames = [
            InterruptionFrame(),  # Stop any ongoing TTS
            UserStartedSpeakingFrame(),  # Signal start of user input
            TranscriptionFrame(
                user_id=self._current_user_id or "user",
                timestamp=self._current_timestamp or str(time.time() * 1000),
                text=text,
            ),
            UserStoppedSpeakingFrame(),  # Signal end of user input
        ]
        
        # Push frames into the pipeline
        for frame in frames:
            await self.push_frame(frame, FrameDirection.DOWNSTREAM)
            
            # IMPORTANT: Mark InterruptionFrame as complete after pushing
            # This prevents "has not completed after 2.0s" warnings
            if isinstance(frame, InterruptionFrame):
                if hasattr(frame, 'complete') and callable(getattr(frame, 'complete', None)):
                    try:
                        await frame.complete()
                        logger.debug("✅ [TextInput] InterruptionFrame marked as complete")
                    except Exception as e:
                        logger.warning(f"⚠️ [TextInput] Failed to complete InterruptionFrame: {e}")
        
        logger.debug("✅ [TextInput] Text frames pushed to pipeline")

    # -------------------------------------------------------------------------
    # Response Publishing (Optional)
    # -------------------------------------------------------------------------
    async def publish_response(
        self,
        text: str,
        in_reply_to: Optional[str] = None,
        metadata: Optional[dict] = None
    ) -> None:
        """
        Publish an LLM response to the chat history via transport.
        
        This method can be called by downstream processors to publish
        responses back to the user interface.
        
        Args:
            text: The response text to publish.
            in_reply_to: Optional message ID this is replying to.
            metadata: Optional metadata for the response.
        """
        if not self._transport:
            logger.debug("⚠️ [TextInput] No transport configured, skipping response publish")
            return
        
        payload = json.dumps({
            "type": "chat_message",
            "messageId": f"{int(time.time() * 1000)}-{os.urandom(4).hex()}",
            "timestamp": time.time() * 1000,
            "sender": "assistant",
            "text": text,
            "inReplyTo": in_reply_to,
            "metadata": metadata or {
                "source": "text_input_service",
                "model": "qwen2.5-coder-14b-instruct",
            }
        })
        
        try:
            if hasattr(self._transport, "_client") and self._transport._client and self._transport._client.room:
                await self._transport._client.room.local_participant.publish_data(
                    payload.encode('utf-8'),
                    reliable=True
                )
                logger.debug(f"✅ [TextInput] Published response to chat history")
        except Exception as e:
            logger.error(f"❌ [TextInput] Failed to publish response: {e}")


# =============================================================================
# Text Response Aggregator
# =============================================================================
class TextResponseAggregator(FrameProcessor):
    """
    Aggregates text responses from the LLM and publishes them to chat history.
    
    This processor sits after the LLM service in the pipeline and captures
    TextFrames containing the assistant's response. It aggregates the response
    text and publishes it to the chat history when the response is complete.
    
    This replaces the need for direct TTS cancel calls and ensures proper
    frame lifecycle management.
    """

    def __init__(self, text_input_service: TextInputService, **kwargs):
        """
        Initialize the response aggregator.
        
        Args:
            text_input_service: The TextInputService instance for publishing.
            **kwargs: Additional arguments passed to FrameProcessor.
        """
        super().__init__(**kwargs)
        self._text_input = text_input_service
        self._current_response = ""
        self._is_collecting = False
        logger.info("📝 [TextResponseAggregator] Initialized")

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        """
        Process frames and capture LLM responses.
        
        Args:
            frame: The incoming frame.
            direction: The frame direction.
        """
        # Capture TextFrames from LLM (downstream direction)
        if isinstance(frame, TextFrame) and direction == FrameDirection.DOWNSTREAM:
            if not self._is_collecting:
                self._is_collecting = True
                self._current_response = ""
            
            self._current_response += frame.text
            logger.debug(f"📝 [TextResponseAggregator] Collecting: {frame.text[:30]}...")
        
        # When response ends, publish it
        if isinstance(frame, LLMFullResponseEndFrame):
            if self._is_collecting and self._current_response.strip():
                await self._publish_response()
            self._is_collecting = False
            self._current_response = ""
        
        # Handle interruption - publish partial response if any
        if isinstance(frame, InterruptionFrame):
            if self._is_collecting and self._current_response.strip():
                logger.debug("🛑 [TextResponseAggregator] Interruption detected, publishing partial response")
                await self._publish_response()
            self._is_collecting = False
            self._current_response = ""
            
            # IMPORTANT: Mark InterruptionFrame as complete
            if hasattr(frame, 'complete') and callable(getattr(frame, 'complete', None)):
                try:
                    await frame.complete()
                    logger.debug("✅ [TextResponseAggregator] InterruptionFrame marked as complete")
                except Exception as e:
                    logger.warning(f"⚠️ [TextResponseAggregator] Failed to complete frame: {e}")
        
        # Always propagate frame downstream
        await super().process_frame(frame, direction)

    async def _publish_response(self) -> None:
        """Publish the collected response to chat history."""
        if not self._current_response.strip():
            return
        
        response_text = self._current_response.strip()
        logger.info(f"📤 [TextResponseAggregator] Publishing response: {response_text[:50]}...")
        
        # Publish via TextInputService
        await self._text_input.publish_response(
            text=response_text,
            metadata={"source": "llm_pipeline"}
        )
