"""
Multi-turn conversation management system for Univox.

Provides intelligent context management with:
- Sliding window conversation history
- Token-based context limiting
- Topic change detection
- Conversation state tracking
"""

from .manager import ConversationManager
from .context import ConversationContext, ConversationTurn
from .topic_detector import TopicDetector
from .token_counter import TokenCounter

__all__ = [
    "ConversationManager",
    "ConversationContext", 
    "ConversationTurn",
    "TopicDetector",
    "TokenCounter",
]