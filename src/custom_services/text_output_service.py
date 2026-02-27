"""
Text Output Service Module for Pipecat

This module provides a text-based output service that captures LLM/assistant
responses from the pipeline and publishes them to chat history via LiveKit
data channel.

The TextOutputService acts as a bridge between the Pipecat pipeline and
external systems (e.g., chat UI), ensuring proper frame lifecycle management
and coordination with other services.

Features:
    - Captures TextFrames from LLM responses
    - Aggregates partial responses into complete messages
    - Publishes responses to chat history via transport
    - Proper InterruptionFrame lifecycle management
    - No frame lifecycle violations (all frames properly completed)
"""

# =============================================================================
# Standard Library Imports
# =============================================================================
import json
import os
import time
from typing import Optional

# =============================================================================
# Third-Party Imports
# =============================================================================
from loguru import logger

# =============================================================================
# Pipecat Framework Imports
# =============================================================================
from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    TextFrame,
    UserStartedSpeakingFrame,
    LLMFullResponseStartFrame,
    LLMFullResponseEndFrame
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor


# =============================================================================
# Text Output Service Class
# =============================================================================
class TextOutputService(FrameProcessor):
    """
    Text output service for capturing and publishing LLM responses.
    
    This service captures TextFrames from the LLM flowing through the pipeline,
    aggregates them into complete responses, and publishes them to the chat
    history via the transport's data channel.
    
    Unlike TTS services that convert text to audio, this service captures
    text output and sends it to external systems (chat UI).
    
    Attributes:
        _transport: Transport for publishing responses.
        _current_response: Buffer for collecting response text.
        _is_collecting: Whether currently collecting a response.
    
    Example:
        >>> text_output = TextOutputService(transport)
        >>> # In pipeline: llm -> text_output -> tts -> output
    """

    # -------------------------------------------------------------------------
    # Initialization
    # -------------------------------------------------------------------------
    def __init__(
        self,
        transport,
        room_name,
        **kwargs
    ):
        """
        Initialize the TextOutput service.
        
        Args:
            transport: Transport for publishing responses to chat history.
            **kwargs: Additional arguments passed to the parent FrameProcessor.
        """
        super().__init__(**kwargs)
        
        # Transport for publishing responses
        self._transport = transport
        
        # Response collection state
        self._current_response = ""
        self._is_collecting = False

        self._room = room_name
        self._last_processed_frame_id = None

        logger.info("💬 [TextOutput] Service initialized")

    # -------------------------------------------------------------------------
    # Frame Processing
    # -------------------------------------------------------------------------
    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        """
        Process incoming frames from the pipeline.
        
        This method handles:
            - TextFrame: Capture response text from LLM
            - LLMFullResponseEndFrame: Response complete, publish it
            - InterruptionFrame: Response interrupted, publish partial
            - UserStartedSpeakingFrame: New user input, publish partial if any
        
        Args:
            frame: The incoming frame to process.
            direction: The direction of frame flow in the pipeline.
        """
        # Capture TextFrames from LLM (downstream direction only)
        if isinstance(frame, TextFrame) and direction == FrameDirection.DOWNSTREAM:
            logger.debug(f"🕵️ [TextOutput DEBUG] ServiceID={id(self)} | FrameID={id(frame)} | Text='{frame.text}'")
            await self._handle_text_frame(frame)

        elif isinstance(frame, LLMFullResponseStartFrame):
            await self._handle_response_start()

        # Response complete - publish it
        elif isinstance(frame, LLMFullResponseEndFrame):
            await self._handle_response_end()
        
        # Response interrupted - publish partial response
        elif isinstance(frame, InterruptionFrame):
            await self._handle_interruption(frame)
        
        # New user input started - publish partial response if any
        elif isinstance(frame, UserStartedSpeakingFrame):
            await self._handle_user_started_speaking()
        
        # IMPORTANT: In Pipecat 0.0.101, super().process_frame() only handles
        # internal state but does NOT propagate frames downstream.
        # We must call BOTH super().process_frame() AND push_frame() to ensure
        # all frames (including TTSAudioRawFrame) reach transport.output()
        await super().process_frame(frame, direction)  # Handle internal state
        await self.push_frame(frame, direction)         # Propagate to next processor

    async def _handle_text_frame(self, frame: TextFrame) -> None:
        """
        Handle TextFrame by collecting response text.
        
        Args:
            frame: The TextFrame containing response text.
        """

        # 🛡️ GUARD: If we just processed this exact frame object, ignore it.
        if id(frame) == self._last_processed_frame_id:
            logger.warning(f"🛡️ [TextOutput] Ignored duplicate frame processing: {id(frame)}")
            return
        self._last_processed_frame_id = id(frame)

        if not self._is_collecting:
            self._is_collecting = True
            self._current_response = ""
        
        self._current_response += frame.text
        logger.debug(f"📝 [TextOutput] Collecting: {frame.text[:200]}...")

    async def _handle_response_start(self) -> None:
        """
        Handle LLMFullResponseStartFrame.
        Resets the buffer and notifies frontend that the bot is starting to speak.
        """
        # 1. Reset Text Buffer (Critical for de-duplication)
        self._current_response = ""
        self._is_collecting = True
        
        # 2. Notify Frontend: "Thinking" -> "Speaking"
        # This allows the UI to stop the loading spinner immediately
        if self._transport and self._room:
            try:
                await self._transport.send_message(
                    "bot_started_speaking",  # Event Name
                    self._room
                )
                logger.debug("📡 [TextOutput] Sent 'bot_started_speaking' event to frontend")
            except Exception as e:
                logger.error(f"❌ [TextOutput] Failed to send start event: {e}")

    async def _handle_response_end(self) -> None:
        """
        Handle LLMFullResponseEndFrame by publishing the complete response.
        """
        if self._is_collecting and self._current_response.strip():
            await self._publish_response()
        
        self._is_collecting = False
        self._current_response = ""

    async def _handle_interruption(self, frame: InterruptionFrame) -> None:
        """
        Handle InterruptionFrame by publishing partial response and completing frame.
        
        Args:
            frame: The InterruptionFrame to handle.
        """
        if self._is_collecting and self._current_response.strip():
            logger.debug("🛑 [TextOutput] Interruption detected, publishing partial response")
            await self._publish_response()
        
        self._is_collecting = False
        self._current_response = ""
        
        # IMPORTANT: Mark InterruptionFrame as complete after processing
        # This prevents "has not completed after 2.0s" warnings from LLMUserAggregator
        await self._complete_frame(frame, "InterruptionFrame")

    async def _handle_user_started_speaking(self) -> None:
        """
        Handle UserStartedSpeakingFrame by publishing partial response if any.
        
        This ensures that if the user starts speaking while the assistant is
        generating a response, any partial response is captured.
        """
        if self._is_collecting and self._current_response.strip():
            logger.debug("🎤 [TextOutput] User started speaking, publishing partial response")
            await self._publish_response()
        
        self._is_collecting = False
        self._current_response = ""

    # -------------------------------------------------------------------------
    # Frame Lifecycle Management
    # -------------------------------------------------------------------------
    async def _complete_frame(self, frame: Frame, frame_name: str) -> None:
        """
        Mark a frame as complete to prevent timeout warnings.
        
        NOTE: In Pipecat 0.0.101, InterruptionFrame does NOT have a complete() method
        that returns a coroutine. The method may exist but returns None, causing
        "object NoneType can't be used in 'await' expression" errors.
        
        We safely handle this by checking if the result is actually awaitable.
        
        Args:
            frame: The frame to complete.
            frame_name: Name of the frame for logging.
        """
        if hasattr(frame, 'complete') and callable(getattr(frame, 'complete', None)):
            try:
                result = frame.complete()
                # Only await if the result is a coroutine/awaitable, not None
                if result is not None and hasattr(result, '__await__'):
                    await result
                    logger.debug(f"✅ [TextOutput] {frame_name} marked as complete")
                else:
                    logger.debug(f"✅ [TextOutput] {frame_name} complete() called (non-async)")
            except Exception as e:
                logger.warning(f"⚠️ [TextOutput] Failed to complete {frame_name}: {e}")

    # -------------------------------------------------------------------------
    # Response Publishing
    # -------------------------------------------------------------------------
    async def _publish_response(self) -> None:
        """
        Publish the collected response to chat history.
        
        This method sends the aggregated response text to the frontend
        via the LiveKit data channel.
        """
        if not self._current_response.strip():
            return
        
        response_text = self._current_response.strip()
        logger.info(f"📤 [TextOutput] Publishing response: {response_text[:200]}...")
        
        payload = json.dumps({
            "type": "chat_message",
            "messageId": self._generate_message_id(),
            "timestamp": time.time() * 1000,
            "sender": "assistant",
            "text": response_text,
            "metadata": {
                "source": "text_output_service",
                "model": "qwen2.5-coder-14b-instruct",
            }
        })
        
        try:
            if (hasattr(self._transport, "_client") and 
                self._transport._client and 
                self._transport._client.room):
                await self._transport._client.room.local_participant.publish_data(
                    payload.encode('utf-8'),
                    reliable=True
                )
                logger.debug("✅ [TextOutput] Published to chat history")
        except Exception as e:
            logger.error(f"❌ [TextOutput] Failed to publish: {e}")

    # -------------------------------------------------------------------------
    # Utility Methods
    # -------------------------------------------------------------------------
    def _generate_message_id(self) -> str:
        """
        Generate a unique message ID.
        
        Returns:
            A unique message identifier.
        """
        return f"{int(time.time() * 1000)}-{os.urandom(4).hex()}"

    # -------------------------------------------------------------------------
    # Public API for Direct Publishing
    # -------------------------------------------------------------------------
    async def publish_text(
        self,
        text: str,
        in_reply_to: Optional[str] = None,
        metadata: Optional[dict] = None
    ) -> None:
        """
        Publish text directly to chat history.
        
        This method can be called externally to publish text without going
        through the frame collection process.
        
        Args:
            text: The text to publish.
            in_reply_to: Optional message ID this is replying to.
            metadata: Optional metadata for the message.
        """
        if not text or not text.strip():
            logger.warning("⚠️ [TextOutput] Cannot publish empty text")
            return
        
        logger.info(f"📤 [TextOutput] Publishing direct text: {text[:200]}...")
        
        payload = json.dumps({
            "type": "chat_message",
            "messageId": self._generate_message_id(),
            "timestamp": time.time() * 1000,
            "sender": "assistant",
            "text": text.strip(),
            "inReplyTo": in_reply_to,
            "metadata": metadata or {
                "source": "text_output_service_direct",
                "model": "qwen2.5-coder-14b-instruct",
            }
        })
        
        try:
            if (hasattr(self._transport, "_client") and 
                self._transport._client and 
                self._transport._client.room):
                await self._transport._client.room.local_participant.publish_data(
                    payload.encode('utf-8'),
                    reliable=True
                )
                logger.debug("✅ [TextOutput] Direct text published to chat history")
        except Exception as e:
            logger.error(f"❌ [TextOutput] Failed to publish direct text: {e}")
