"""
Pipecat frame processor for multi-turn conversation management.

Integrates the ConversationManager with the Pipecat pipeline,
handling conversation context, topic detection, and resets.
"""

import logging
from typing import Optional

from pipecat.processors.frame_processor import FrameProcessor
from pipecat.frames.frames import (
    Frame, TranscriptionFrame, LLMFullResponseEndFrame,
    TextFrame, StartFrame
)
from pipecat.frames.frames import LLMMessagesUpdateFrame

from ..conversation.manager import ConversationManager, ConversationState
from ..utils import log_print, INFO, DEBUG, SUCCESS

logger = logging.getLogger(__name__)


class ConversationContextFrame(Frame):
    """Frame containing updated conversation context for LLM."""
    
    def __init__(self, messages: list, context_info: dict):
        super().__init__()
        self.messages = messages
        self.context_info = context_info


class MultiTurnConversationProcessor(FrameProcessor):
    """
    Pipecat processor for multi-turn conversation management.
    
    Features:
    - Maintains conversation history across turns
    - Detects topic changes
    - Manages context window size
    - Handles PTT-based resets intelligently
    """
    
    def __init__(
        self,
        system_message: str = "You are a helpful AI assistant.",
        max_turns: int = 5,
        max_tokens: int = 2000,
        enable_topic_detection: bool = True,
        enable_sliding_window: bool = True,
        ptt_resets_context: bool = False,  # If True, PTT clears all; False = smart reset
        **kwargs
    ):
        """
        Initialize multi-turn conversation processor.
        
        Args:
            system_message: System message for LLM
            max_turns: Maximum turns to keep in context
            max_tokens: Maximum tokens in context
            enable_topic_detection: Whether to detect topic changes
            enable_sliding_window: Whether to use sliding window
            ptt_resets_context: If True, PTT clears all context (old behavior)
        """
        super().__init__(**kwargs)
        
        self.system_message = system_message
        self.ptt_resets_context = ptt_resets_context
        
        # Initialize conversation manager
        self.manager = ConversationManager(
            system_message=system_message,
            max_turns=max_turns,
            max_tokens=max_tokens,
            enable_topic_detection=enable_topic_detection,
            enable_summarization=enable_sliding_window,
            on_topic_change=self._on_topic_change,
            on_context_reset=self._on_context_reset
        )
        
        # Track pending user message
        self._pending_user_message: Optional[str] = None
        self._awaiting_response: bool = False
        
        logger.info(
            f"MultiTurnConversationProcessor initialized: "
            f"max_turns={max_turns}, topic_detection={enable_topic_detection}, "
            f"ptt_resets={ptt_resets_context}"
        )
    
    async def process_frame(self, frame: Frame, direction):
        """Process frames and manage conversation context."""
        
        # Log all incoming frames for debugging
        frame_type = type(frame).__name__
        logger.debug(f"[MultiTurnConversationProcessor] Received frame: {frame_type}")
        
        # Handle StartFrame - initialize processor
        if isinstance(frame, StartFrame):
            logger.info("[MultiTurnConversationProcessor] StartFrame received - initializing")
            await super().process_frame(frame, direction)
            logger.info("[MultiTurnConversationProcessor] StartFrame processed successfully")
            return
        
        # Handle transcription - new user input
        if isinstance(frame, TranscriptionFrame):
            log_print(f"📤 Sending to LLM: '{frame.text[:60]}...'" if len(frame.text) > 60 else f"📤 Sending to LLM: '{frame.text}'", INFO)
            await self._handle_user_input(frame.text, direction)
            # Forward the transcription frame
            await self.push_frame(frame, direction)
            return
        
        # Handle end of LLM response - add assistant response to context
        if isinstance(frame, LLMFullResponseEndFrame):
            await self._handle_response_complete(direction)
            await self.push_frame(frame, direction)
            return
        
        # Handle text frames from LLM (accumulate for context)
        if isinstance(frame, TextFrame):
            # Store text for later addition to context
            if not hasattr(self, '_current_response_parts'):
                self._current_response_parts = []
            self._current_response_parts.append(frame.text)
            # Log ALL chunks of LLM response with their content for debugging
            chunk_num = len(self._current_response_parts)
            log_print(f"📥 LLM Chunk #{chunk_num}: '{frame.text}'", DEBUG)
            await self.push_frame(frame, direction)
            return
        
        # Pass through all other frames
        await self.push_frame(frame, direction)
    
    async def _handle_user_input(self, text: str, direction):
        """Process new user input and update context."""
        logger.debug(f"Processing user input: {text[:50]}...")
        
        # Process through conversation manager
        result = self.manager.process_user_message(text)
        
        # Log context info
        ctx_info = result["context_info"]
        logger.info(
            f"Context: turns={ctx_info['turn_count']}, "
            f"tokens={ctx_info['estimated_tokens']}, "
            f"action={result['action']}"
        )
        
        # If topic changed and we're not in PTT reset mode, log it
        if result["topic_changed"] and not self.ptt_resets_context:
            logger.info(f"Topic change detected, action: {result['action']}")
        
        # Store pending message
        self._pending_user_message = text
        self._awaiting_response = True
        
        # Clear accumulated response parts
        self._current_response_parts = []
    
    async def _handle_response_complete(self, direction):
        """Handle completion of LLM response."""
        if not self._awaiting_response:
            return
        
        # Get accumulated response text
        if hasattr(self, '_current_response_parts') and self._current_response_parts:
            response_text = "".join(self._current_response_parts)
            self._current_response_parts = []
            
            # Log the complete LLM response
            log_print(f"✅ LLM Response Complete ({len(response_text)} chars): '{response_text[:80]}...'" if len(response_text) > 80 else f"✅ LLM Response Complete: '{response_text}'", SUCCESS)
            
            # Add to conversation context
            info = self.manager.add_assistant_response(response_text)
            logger.debug(f"Added assistant response: {info}")
        
        self._awaiting_response = False
        self._pending_user_message = None
    
    async def handle_ptt_pressed(self, direction):
        """
        Handle PTT button press.
        
        If ptt_resets_context is True, clears all context (old behavior).
        Otherwise, uses smart topic detection to decide whether to reset.
        """
        if self.ptt_resets_context:
            # Old behavior: clear everything
            logger.info("PTT pressed: Clearing all context (legacy mode)")
            self.manager.reset_context()
        else:
            # Smart behavior: mark potential topic change
            logger.info("PTT pressed: Checking for topic change")
            
            # If we have active conversation, consider it a topic boundary
            if self.manager.turn_count > 0:
                self.manager.force_topic_change(reason="ptt_pressed")
                logger.info("Topic boundary marked due to PTT press")
    
    def get_current_messages(self) -> list:
        """Get current conversation messages for LLM context."""
        return self.manager.get_context_for_llm()
    
    def get_debug_info(self) -> dict:
        """Get debug information about conversation state."""
        return self.manager.get_debug_info()
    
    def _on_topic_change(self, result):
        """Callback when topic change is detected."""
        logger.info(f"Topic change: {result.reason} (confidence: {result.confidence:.2f})")
    
    def _on_context_reset(self):
        """Callback when context is reset."""
        logger.info("Conversation context reset")
    
    def reset_conversation(self):
        """Manually reset the conversation."""
        self.manager.reset_context()
        self._awaiting_response = False
        self._pending_user_message = None
        if hasattr(self, '_current_response_parts'):
            self._current_response_parts = []