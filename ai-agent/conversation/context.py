"""
Conversation context management with sliding window support.
"""

from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from datetime import datetime
import json


@dataclass
class ConversationTurn:
    """Represents a single turn in the conversation."""
    role: str  # "user" or "assistant"
    content: str
    timestamp: datetime = field(default_factory=datetime.now)
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    # Token count cache
    _token_count: Optional[int] = field(default=None, repr=False)
    
    def to_message(self) -> Dict[str, str]:
        """Convert to LLM message format."""
        return {"role": self.role, "content": self.content}
    
    def estimate_tokens(self) -> int:
        """
        Estimate token count using a simple approximation.
        ~4 characters per token for English text.
        """
        if self._token_count is None:
            # Simple estimation: 1 token ≈ 4 characters
            self._token_count = max(1, len(self.content) // 4)
        return self._token_count


@dataclass
class ConversationContext:
    """
    Manages conversation history with sliding window and token limits.
    
    Features:
    - Maintains recent N turns (sliding window)
    - Tracks total token count
    - Supports summarization of older turns
    - Handles topic boundaries
    """
    
    system_message: str = "You are a helpful AI assistant."
    max_turns: int = 5
    max_tokens: int = 2000
    enable_summarization: bool = True
    
    # Internal state
    _turns: List[ConversationTurn] = field(default_factory=list, repr=False)
    _summary: Optional[str] = field(default=None, repr=False)
    _total_tokens: int = field(default=0, repr=False)
    _topic_boundaries: List[int] = field(default_factory=list, repr=False)
    
    def __post_init__(self):
        """Initialize token count with system message."""
        self._total_tokens = max(1, len(self.system_message) // 4)
    
    @property
    def turns(self) -> List[ConversationTurn]:
        """Get current conversation turns."""
        return self._turns.copy()
    
    @property
    def turn_count(self) -> int:
        """Get number of turns in context."""
        return len(self._turns)
    
    @property
    def total_tokens(self) -> int:
        """Get estimated total token count."""
        return self._total_tokens
    
    @property
    def is_empty(self) -> bool:
        """Check if context has no conversation turns."""
        return len(self._turns) == 0
    
    def add_turn(self, role: str, content: str, metadata: Optional[Dict[str, Any]] = None) -> ConversationTurn:
        """
        Add a new conversation turn.
        
        Automatically manages context window by:
        1. Adding the new turn
        2. Removing oldest turns if max_turns exceeded
        3. Recalculating token count
        
        Args:
            role: "user" or "assistant"
            content: The message content
            metadata: Optional metadata about the turn
            
        Returns:
            The created ConversationTurn
        """
        turn = ConversationTurn(
            role=role,
            content=content,
            metadata=metadata or {}
        )
        
        self._turns.append(turn)
        self._total_tokens += turn.estimate_tokens()
        
        # Apply sliding window
        self._enforce_turn_limit()
        
        # Enforce token limit
        self._enforce_token_limit()
        
        return turn
    
    def _enforce_turn_limit(self):
        """Remove oldest turns if exceeding max_turns."""
        while len(self._turns) > self.max_turns:
            removed = self._turns.pop(0)
            self._total_tokens -= removed.estimate_tokens()
            
            # Adjust topic boundaries
            self._topic_boundaries = [
                max(0, b - 1) for b in self._topic_boundaries if b > 0
            ]
    
    def _enforce_token_limit(self):
        """Remove oldest turns if exceeding max_tokens."""
        while self._total_tokens > self.max_tokens and len(self._turns) > 1:
            removed = self._turns.pop(0)
            self._total_tokens -= removed.estimate_tokens()
            
            # Adjust topic boundaries
            self._topic_boundaries = [
                max(0, b - 1) for b in self._topic_boundaries if b > 0
            ]
    
    def mark_topic_boundary(self):
        """Mark the current position as a topic boundary."""
        self._topic_boundaries.append(len(self._turns))
    
    def get_messages(self, include_summary: bool = True) -> List[Dict[str, str]]:
        """
        Get conversation as LLM message format.
        
        Args:
            include_summary: Whether to include summary of older context
            
        Returns:
            List of message dictionaries
        """
        messages = [{"role": "system", "content": self.system_message}]
        
        # Add summary if available and enabled
        if include_summary and self._summary and self.enable_summarization:
            messages.append({
                "role": "system", 
                "content": f"Previous conversation summary: {self._summary}"
            })
        
        # Add conversation turns
        messages.extend([turn.to_message() for turn in self._turns])
        
        return messages
    
    def get_recent_context(self, n_turns: Optional[int] = None) -> List[Dict[str, str]]:
        """
        Get only the most recent N turns.
        
        Args:
            n_turns: Number of turns to include (default: max_turns)
            
        Returns:
            List of message dictionaries
        """
        n = n_turns or self.max_turns
        recent_turns = self._turns[-n:] if n < len(self._turns) else self._turns
        
        messages = [{"role": "system", "content": self.system_message}]
        messages.extend([turn.to_message() for turn in recent_turns])
        
        return messages
    
    def clear(self, keep_system_message: bool = True):
        """
        Clear conversation context.
        
        Args:
            keep_system_message: Whether to preserve system message
        """
        self._turns.clear()
        self._summary = None
        self._topic_boundaries.clear()
        
        if keep_system_message:
            self._total_tokens = max(1, len(self.system_message) // 4)
        else:
            self._total_tokens = 0
    
    def reset_for_new_topic(self):
        """Reset context for a new topic while keeping summary."""
        if self._turns and self.enable_summarization:
            # Create a simple summary of current conversation
            topics = []
            for turn in self._turns[-3:]:  # Last 3 turns
                preview = turn.content[:50] + "..." if len(turn.content) > 50 else turn.content
                topics.append(f"{turn.role}: {preview}")
            
            self._summary = " | ".join(topics) if topics else None
        
        self._turns.clear()
        self._topic_boundaries.clear()
        self._total_tokens = max(1, len(self.system_message) // 4)
        if self._summary:
            self._total_tokens += max(1, len(self._summary) // 4)
    
    def get_conversation_preview(self, max_length: int = 200) -> str:
        """Get a preview of the conversation for logging."""
        if not self._turns:
            return "[Empty conversation]"
        
        preview_parts = []
        for turn in self._turns[-3:]:  # Last 3 turns
            content = turn.content[:50] + "..." if len(turn.content) > 50 else turn.content
            preview_parts.append(f"{turn.role}: {content}")
        
        return " | ".join(preview_parts)
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize context to dictionary."""
        return {
            "system_message": self.system_message,
            "max_turns": self.max_turns,
            "max_tokens": self.max_tokens,
            "turns": [
                {
                    "role": turn.role,
                    "content": turn.content,
                    "timestamp": turn.timestamp.isoformat(),
                    "metadata": turn.metadata
                }
                for turn in self._turns
            ],
            "summary": self._summary,
            "total_tokens": self._total_tokens,
            "topic_boundaries": self._topic_boundaries
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ConversationContext":
        """Deserialize context from dictionary."""
        context = cls(
            system_message=data.get("system_message", "You are a helpful AI assistant."),
            max_turns=data.get("max_turns", 5),
            max_tokens=data.get("max_tokens", 2000),
            enable_summarization=data.get("enable_summarization", True)
        )
        
        # Restore turns
        for turn_data in data.get("turns", []):
            turn = ConversationTurn(
                role=turn_data["role"],
                content=turn_data["content"],
                timestamp=datetime.fromisoformat(turn_data["timestamp"]),
                metadata=turn_data.get("metadata", {})
            )
            context._turns.append(turn)
        
        context._summary = data.get("summary")
        context._total_tokens = data.get("total_tokens", 0)
        context._topic_boundaries = data.get("topic_boundaries", [])
        
        return context