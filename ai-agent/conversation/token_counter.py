"""
Token counting utilities for conversation context management.
"""

import re
from typing import List, Dict, Optional
import logging

logger = logging.getLogger(__name__)


class TokenCounter:
    """
    Estimates token counts for text and conversations.
    
    Uses multiple strategies:
    1. Simple character-based estimation (~4 chars/token for English)
    2. Word-based estimation for better accuracy
    3. Optional tiktoken integration for precise counting
    """
    
    # Average characters per token for different languages
    CHARS_PER_TOKEN = {
        "en": 4.0,
        "zh": 2.5,  # Chinese characters are more token-dense
        "ja": 2.5,
        "ko": 2.5,
        "default": 4.0
    }
    
    # Words per token (rough estimate)
    WORDS_PER_TOKEN = 0.75
    
    def __init__(self, model: Optional[str] = None):
        """
        Initialize token counter.
        
        Args:
            model: Optional model name for model-specific counting
        """
        self.model = model
        self._tiktoken_encoder = None
        
        # Try to import tiktoken for accurate counting
        try:
            import tiktoken
            if model:
                try:
                    self._tiktoken_encoder = tiktoken.encoding_for_model(model)
                except KeyError:
                    # Fall back to cl100k_base for unknown models
                    self._tiktoken_encoder = tiktoken.get_encoding("cl100k_base")
            else:
                self._tiktoken_encoder = tiktoken.get_encoding("cl100k_base")
            logger.info(f"Using tiktoken for accurate token counting (model: {model or 'default'})")
        except ImportError:
            logger.debug("tiktoken not available, using estimation")
        except Exception as e:
            logger.warning(f"Failed to initialize tiktoken: {e}")
    
    def count_tokens(self, text: str) -> int:
        """
        Count tokens in text.
        
        Args:
            text: Input text
            
        Returns:
            Estimated token count
        """
        if not text:
            return 0
        
        # Use tiktoken if available
        if self._tiktoken_encoder:
            try:
                return len(self._tiktoken_encoder.encode(text))
            except Exception as e:
                logger.warning(f"tiktoken failed, falling back to estimation: {e}")
        
        # Fall back to estimation
        return self._estimate_tokens(text)
    
    def _estimate_tokens(self, text: str) -> int:
        """
        Estimate token count using heuristics.
        
        Strategy:
        1. Detect language
        2. Use character-based estimation
        3. Use word-based as secondary check
        4. Return conservative (higher) estimate
        """
        # Detect if text contains CJK characters
        has_cjk = bool(re.search(r'[\u4e00-\u9fff\u3040-\u309f\u30a0-\u30ff\uac00-\ud7af]', text))
        
        # Character-based estimate
        if has_cjk:
            char_estimate = len(text) / self.CHARS_PER_TOKEN["zh"]
        else:
            char_estimate = len(text) / self.CHARS_PER_TOKEN["en"]
        
        # Word-based estimate
        words = len(text.split())
        word_estimate = words / self.WORDS_PER_TOKEN
        
        # Use the higher estimate to be conservative
        # Add 10% buffer for special tokens, formatting, etc.
        estimate = max(char_estimate, word_estimate) * 1.1
        
        return max(1, int(estimate))
    
    def count_message_tokens(self, message: Dict[str, str]) -> int:
        """
        Count tokens in a message (including overhead).
        
        Args:
            message: Message dict with 'role' and 'content'
            
        Returns:
            Token count including message overhead
        """
        # Base tokens for message format
        overhead = 4  # <|start|>, role, content, <|end|>
        
        content = message.get("content", "")
        role = message.get("role", "")
        
        content_tokens = self.count_tokens(content)
        role_tokens = self.count_tokens(role)
        
        return overhead + role_tokens + content_tokens
    
    def count_conversation_tokens(
        self, 
        messages: List[Dict[str, str]],
        include_system: bool = True
    ) -> int:
        """
        Count total tokens in a conversation.
        
        Args:
            messages: List of message dictionaries
            include_system: Whether to include system message in count
            
        Returns:
            Total token count
        """
        total = 0
        
        for msg in messages:
            if msg.get("role") == "system" and not include_system:
                continue
            total += self.count_message_tokens(msg)
        
        # Add conversation overhead
        total += 2  # Conversation start/end tokens
        
        return total
    
    def get_context_fit(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int,
        reserve_tokens: int = 100
    ) -> tuple[List[Dict[str, str]], int]:
        """
        Determine which messages fit within token limit.
        
        Args:
            messages: Full list of messages
            max_tokens: Maximum allowed tokens
            reserve_tokens: Tokens to reserve for response
            
        Returns:
            Tuple of (fitting_messages, total_tokens)
        """
        available_tokens = max_tokens - reserve_tokens
        
        # Always include system message first
        system_messages = [m for m in messages if m.get("role") == "system"]
        other_messages = [m for m in messages if m.get("role") != "system"]
        
        # Count system messages
        system_tokens = sum(
            self.count_message_tokens(m) for m in system_messages
        )
        
        if system_tokens > available_tokens:
            logger.warning("System messages exceed token limit!")
            return system_messages, system_tokens
        
        remaining_tokens = available_tokens - system_tokens
        fitting_messages = list(system_messages)
        
        # Add messages from most recent backwards
        for msg in reversed(other_messages):
            msg_tokens = self.count_message_tokens(msg)
            
            if msg_tokens <= remaining_tokens:
                fitting_messages.insert(len(system_messages), msg)
                remaining_tokens -= msg_tokens
            else:
                break
        
        total_tokens = available_tokens - remaining_tokens
        return fitting_messages, total_tokens
    
    def estimate_remaining_tokens(
        self,
        current_tokens: int,
        max_tokens: int,
        safety_margin: float = 0.1
    ) -> int:
        """
        Calculate safe remaining token budget.
        
        Args:
            current_tokens: Current token count
            max_tokens: Maximum allowed tokens
            safety_margin: Safety margin as fraction (0.1 = 10%)
            
        Returns:
            Safe remaining token budget
        """
        safe_max = int(max_tokens * (1 - safety_margin))
        return max(0, safe_max - current_tokens)
    
    def will_fit(
        self,
        messages: List[Dict[str, str]],
        new_message: Dict[str, str],
        max_tokens: int,
        reserve_tokens: int = 100
    ) -> bool:
        """
        Check if adding a new message would exceed token limit.
        
        Args:
            messages: Current messages
            new_message: Message to add
            max_tokens: Maximum allowed tokens
            reserve_tokens: Tokens to reserve
            
        Returns:
            True if message fits, False otherwise
        """
        current_tokens = self.count_conversation_tokens(messages)
        new_tokens = self.count_message_tokens(new_message)
        
        return (current_tokens + new_tokens) <= (max_tokens - reserve_tokens)