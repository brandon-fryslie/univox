"""
Main conversation manager that orchestrates context, topic detection,
and token management for multi-turn conversations.
"""

import logging
from typing import List, Dict, Any, Optional, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum, auto

from .context import ConversationContext, ConversationTurn
from .topic_detector import TopicDetector, TopicChangeResult
from .token_counter import TokenCounter

logger = logging.getLogger(__name__)


class ConversationState(Enum):
    """States of a conversation."""
    IDLE = auto()
    ACTIVE = auto()
    AWAITING_RESPONSE = auto()
    TOPIC_CHANGED = auto()
    RESET_NEEDED = auto()


@dataclass
class ConversationMetrics:
    """Metrics for conversation tracking."""
    total_turns: int = 0
    total_tokens_used: int = 0
    topic_changes: int = 0
    context_resets: int = 0
    start_time: datetime = field(default_factory=datetime.now)
    last_activity: datetime = field(default_factory=datetime.now)
    
    @property
    def duration_seconds(self) -> float:
        """Get conversation duration in seconds."""
        return (datetime.now() - self.start_time).total_seconds()
    
    @property
    def idle_seconds(self) -> float:
        """Get idle time in seconds."""
        return (datetime.now() - self.last_activity).total_seconds()


class ConversationManager:
    """
    Manages multi-turn conversations with intelligent context handling.
    
    Features:
    - Sliding window context management
    - Automatic topic change detection
    - Token budget enforcement
    - Conversation state tracking
    - Configurable reset strategies
    """
    
    def __init__(
        self,
        system_message: str = "You are a helpful AI assistant.",
        max_turns: int = 5,
        max_tokens: int = 2000,
        token_reserve: int = 500,
        topic_change_threshold: float = 0.7,
        idle_timeout_seconds: float = 300.0,  # 5 minutes
        enable_summarization: bool = True,
        enable_topic_detection: bool = True,
        llm_model: Optional[str] = None,
        on_topic_change: Optional[Callable[[TopicChangeResult], None]] = None,
        on_context_reset: Optional[Callable[[], None]] = None
    ):
        """
        Initialize conversation manager.
        
        Args:
            system_message: System message for LLM context
            max_turns: Maximum conversation turns to keep
            max_tokens: Maximum tokens in context
            token_reserve: Tokens to reserve for response
            topic_change_threshold: Confidence threshold for topic change
            idle_timeout_seconds: Seconds before considering conversation idle
            enable_summarization: Whether to summarize old context
            enable_topic_detection: Whether to detect topic changes
            llm_model: Model name for token counting
            on_topic_change: Callback when topic changes
            on_context_reset: Callback when context is reset
        """
        self.system_message = system_message
        self.max_turns = max_turns
        self.max_tokens = max_tokens
        self.token_reserve = token_reserve
        self.topic_change_threshold = topic_change_threshold
        self.idle_timeout_seconds = idle_timeout_seconds
        self.enable_summarization = enable_summarization
        self.enable_topic_detection = enable_topic_detection
        
        # Callbacks
        self._on_topic_change = on_topic_change
        self._on_context_reset = on_context_reset
        
        # Initialize components
        self.context = ConversationContext(
            system_message=system_message,
            max_turns=max_turns,
            max_tokens=max_tokens,
            enable_summarization=enable_summarization
        )
        self.topic_detector = TopicDetector()
        self.token_counter = TokenCounter(model=llm_model)
        
        # State tracking
        self._state = ConversationState.IDLE
        self._metrics = ConversationMetrics()
        self._last_user_message: Optional[str] = None
        self._pending_response: bool = False
        
        logger.info(
            f"ConversationManager initialized: max_turns={max_turns}, "
            f"max_tokens={max_tokens}, topic_detection={enable_topic_detection}"
        )
    
    @property
    def state(self) -> ConversationState:
        """Get current conversation state."""
        return self._state
    
    @property
    def metrics(self) -> ConversationMetrics:
        """Get conversation metrics."""
        return self._metrics
    
    @property
    def is_active(self) -> bool:
        """Check if conversation is active."""
        return self._state in (ConversationState.ACTIVE, ConversationState.AWAITING_RESPONSE)
    
    @property
    def turn_count(self) -> int:
        """Get number of turns in current context."""
        return self.context.turn_count
    
    def process_user_message(
        self,
        message: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Process a new user message and determine context handling.
        
        Args:
            message: User message text
            metadata: Optional metadata about the message
            
        Returns:
            Dict with:
                - messages: List of messages for LLM
                - action: Recommended action ("continue", "reset", "summarize")
                - topic_changed: Whether topic change was detected
                - context_info: Additional context information
        """
        # Check for idle timeout
        if self._check_idle_timeout():
            logger.info("Conversation idle timeout - resetting context")
            self.reset_context()
        
        # Update metrics
        self._metrics.total_turns += 1
        self._metrics.last_activity = datetime.now()
        
        # Detect topic change if enabled
        topic_result = None
        if self.enable_topic_detection and self._last_user_message:
            history = self._get_message_history()
            topic_result = self.topic_detector.detect_topic_change(
                current_message=message,
                conversation_history=history,
                last_topic=None  # Could track this for better detection
            )
            
            if topic_result.changed and topic_result.confidence >= self.topic_change_threshold:
                logger.info(
                    f"Topic change detected (confidence: {topic_result.confidence:.2f}): "
                    f"{topic_result.reason}"
                )
                self._metrics.topic_changes += 1
                self._state = ConversationState.TOPIC_CHANGED
                
                # Execute callback
                if self._on_topic_change:
                    try:
                        self._on_topic_change(topic_result)
                    except Exception as e:
                        logger.error(f"Topic change callback error: {e}")
                
                # Handle based on suggested action
                if topic_result.suggested_action == "reset":
                    self.reset_context()
                elif topic_result.suggested_action == "summarize":
                    self.context.reset_for_new_topic()
        
        # Add user message to context
        turn = self.context.add_turn(
            role="user",
            content=message,
            metadata=metadata
        )
        
        # Update state
        self._state = ConversationState.AWAITING_RESPONSE
        self._last_user_message = message
        self._pending_response = True
        
        # Get messages for LLM
        messages = self.context.get_messages(include_summary=True)
        
        # Verify token budget
        token_info = self._check_token_budget(messages)
        
        # Build result
        result = {
            "messages": messages,
            "action": topic_result.suggested_action if topic_result else "continue",
            "topic_changed": topic_result.changed if topic_result else False,
            "context_info": {
                "turn_count": self.context.turn_count,
                "total_tokens": self.context.total_tokens,
                "estimated_tokens": token_info["estimated_tokens"],
                "token_budget_ok": token_info["within_budget"],
                "state": self._state.name
            }
        }
        
        logger.debug(
            f"Processed user message: turns={result['context_info']['turn_count']}, "
            f"tokens={result['context_info']['estimated_tokens']}, "
            f"action={result['action']}"
        )
        
        return result
    
    def add_assistant_response(
        self,
        response: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Add assistant response to conversation.
        
        Args:
            response: Assistant's response text
            metadata: Optional metadata
            
        Returns:
            Updated context information
        """
        # Add to context
        turn = self.context.add_turn(
            role="assistant",
            content=response,
            metadata=metadata
        )
        
        # Update state
        self._state = ConversationState.ACTIVE
        self._pending_response = False
        
        # Update metrics
        self._metrics.total_tokens_used = self.context.total_tokens
        
        logger.debug(f"Added assistant response: {len(response)} chars")
        
        return {
            "turn_count": self.context.turn_count,
            "total_tokens": self.context.total_tokens,
            "state": self._state.name
        }
    
    def get_context_for_llm(self) -> List[Dict[str, str]]:
        """
        Get current conversation context formatted for LLM.
        
        Returns:
            List of message dictionaries
        """
        return self.context.get_messages(include_summary=True)
    
    def reset_context(self, preserve_summary: bool = False):
        """
        Reset conversation context.
        
        Args:
            preserve_summary: Whether to preserve conversation summary
        """
        logger.info("Resetting conversation context")
        
        if preserve_summary and self.enable_summarization:
            self.context.reset_for_new_topic()
        else:
            self.context.clear(keep_system_message=True)
        
        self._state = ConversationState.IDLE
        self._metrics.context_resets += 1
        self._pending_response = False
        
        # Execute callback
        if self._on_context_reset:
            try:
                self._on_context_reset()
            except Exception as e:
                logger.error(f"Context reset callback error: {e}")
    
    def force_topic_change(self, reason: str = "manual"):
        """
        Force a topic change (e.g., when PTT is pressed).
        
        Args:
            reason: Reason for forced topic change
        """
        logger.info(f"Forced topic change: {reason}")
        
        self._metrics.topic_changes += 1
        
        # Reset with summary if we have conversation history
        if self.context.turn_count > 0 and self.enable_summarization:
            self.context.reset_for_new_topic()
            self._state = ConversationState.TOPIC_CHANGED
        else:
            self.reset_context()
    
    def get_conversation_summary(self) -> str:
        """Get a summary of the current conversation."""
        return self.context.get_conversation_preview()
    
    def _get_message_history(self) -> List[str]:
        """Get list of previous message contents."""
        return [
            turn.content 
            for turn in self.context.turns 
            if turn.role == "user"
        ]
    
    def _check_token_budget(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        """Check if messages fit within token budget."""
        estimated = self.token_counter.count_conversation_tokens(
            messages, 
            include_system=True
        )
        
        available = self.max_tokens - self.token_reserve
        within_budget = estimated <= available
        
        if not within_budget:
            logger.warning(
                f"Token budget exceeded: {estimated} > {available} "
                f"(max: {self.max_tokens}, reserve: {self.token_reserve})"
            )
        
        return {
            "estimated_tokens": estimated,
            "available_tokens": available,
            "within_budget": within_budget,
            "overage": max(0, estimated - available)
        }
    
    def _check_idle_timeout(self) -> bool:
        """Check if conversation has been idle too long."""
        if self._metrics.idle_seconds > self.idle_timeout_seconds:
            return True
        return False
    
    def get_debug_info(self) -> Dict[str, Any]:
        """Get debug information about conversation state."""
        return {
            "state": self._state.name,
            "metrics": {
                "total_turns": self._metrics.total_turns,
                "total_tokens_used": self._metrics.total_tokens_used,
                "topic_changes": self._metrics.topic_changes,
                "context_resets": self._metrics.context_resets,
                "duration_seconds": self._metrics.duration_seconds,
                "idle_seconds": self._metrics.idle_seconds
            },
            "context": {
                "turn_count": self.context.turn_count,
                "total_tokens": self.context.total_tokens,
                "is_empty": self.context.is_empty
            },
            "config": {
                "max_turns": self.max_turns,
                "max_tokens": self.max_tokens,
                "topic_detection": self.enable_topic_detection,
                "summarization": self.enable_summarization
            }
        }