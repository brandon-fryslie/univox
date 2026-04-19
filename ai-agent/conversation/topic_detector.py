"""
Topic change detection for conversation management.

Detects when a conversation shifts to a new topic, which triggers
context reset to prevent confusing the LLM with unrelated history.
"""

import re
from typing import List, Optional, Dict, Any
from dataclasses import dataclass
from collections import Counter
import logging

logger = logging.getLogger(__name__)


@dataclass
class TopicChangeResult:
    """Result of topic change detection."""
    changed: bool
    confidence: float  # 0.0 to 1.0
    reason: str
    suggested_action: str  # "continue", "reset", "summarize"


class TopicDetector:
    """
    Detects topic changes in conversations using multiple strategies:
    
    1. Explicit topic markers ("let's talk about something else")
    2. Keyword overlap analysis
    3. Semantic similarity (if embeddings available)
    4. Question type changes
    5. Temporal gaps
    """
    
    # Explicit topic change indicators
    TOPIC_CHANGE_PHRASES = [
        r"let's talk about",
        r"switching (topics|gears)",
        r"moving on to",
        r"changing (the )?subject",
        r"(anyway|by the way)",
        r"speaking of",
        r"that reminds me",
        r"on a different note",
        r"(new|different) (topic|question)",
        r"(forget|disregard) (that|what I said)",
        r"(actually|wait),",
        r"(back to|returning to)",
        r"(unrelated|separate) (question|topic)",
    ]
    
    # Question type indicators
    QUESTION_TYPES = {
        "factual": [r"what is", r"who is", r"when did", r"where is", r"how many", r"how much"],
        "procedural": [r"how (do|can|to)", r"steps to", r"guide", r"tutorial"],
        "opinion": [r"what do you think", r"opinion", r"recommend", r"suggest", r"best way"],
        "creative": [r"write", r"create", r"generate", r"imagine", r"story"],
        "technical": [r"code", r"program", r"function", r"api", r"error", r"bug", r"debug"],
    }
    
    def __init__(
        self,
        similarity_threshold: float = 0.3,
        keyword_overlap_threshold: float = 0.2,
        min_words_for_analysis: int = 3
    ):
        """
        Initialize topic detector.
        
        Args:
            similarity_threshold: Minimum similarity to consider same topic
            keyword_overlap_threshold: Minimum keyword overlap ratio
            min_words_for_analysis: Minimum words needed for analysis
        """
        self.similarity_threshold = similarity_threshold
        self.keyword_overlap_threshold = keyword_overlap_threshold
        self.min_words_for_analysis = min_words_for_analysis
        
        # Compile regex patterns
        self._topic_patterns = [re.compile(p, re.IGNORECASE) for p in self.TOPIC_CHANGE_PHRASES]
        self._question_patterns = {
            qtype: [re.compile(p, re.IGNORECASE) for p in patterns]
            for qtype, patterns in self.QUESTION_TYPES.items()
        }
    
    def detect_topic_change(
        self,
        current_message: str,
        conversation_history: List[str],
        last_topic: Optional[str] = None
    ) -> TopicChangeResult:
        """
        Detect if the current message represents a topic change.
        
        Args:
            current_message: The new message to analyze
            conversation_history: Previous messages in conversation
            last_topic: Optional last detected topic
            
        Returns:
            TopicChangeResult with detection details
        """
        if not conversation_history:
            # First message - always new topic
            return TopicChangeResult(
                changed=True,
                confidence=1.0,
                reason="First message in conversation",
                suggested_action="continue"
            )
        
        # Check 1: Explicit topic change phrases
        explicit_result = self._check_explicit_markers(current_message)
        if explicit_result.changed:
            return explicit_result
        
        # Check 2: Keyword overlap
        overlap_result = self._check_keyword_overlap(current_message, conversation_history)
        if overlap_result.changed:
            return overlap_result
        
        # Check 3: Question type change
        question_result = self._check_question_type_change(current_message, conversation_history)
        if question_result.changed:
            return question_result
        
        # Check 4: Contextual coherence (simple version)
        coherence_result = self._check_contextual_coherence(current_message, conversation_history)
        
        return coherence_result
    
    def _check_explicit_markers(self, message: str) -> TopicChangeResult:
        """Check for explicit topic change phrases."""
        message_lower = message.lower()
        
        for pattern in self._topic_patterns:
            if pattern.search(message_lower):
                matched = pattern.pattern[:50]  # Truncate for logging
                logger.debug(f"Explicit topic change detected: '{matched}'")
                return TopicChangeResult(
                    changed=True,
                    confidence=0.9,
                    reason=f"Explicit topic change phrase detected",
                    suggested_action="reset"
                )
        
        return TopicChangeResult(
            changed=False,
            confidence=0.0,
            reason="No explicit markers found",
            suggested_action="continue"
        )
    
    def _check_keyword_overlap(
        self,
        current_message: str,
        history: List[str]
    ) -> TopicChangeResult:
        """Check keyword overlap with recent conversation."""
        # Extract keywords from current message
        current_keywords = self._extract_keywords(current_message)
        
        if len(current_keywords) < self.min_words_for_analysis:
            return TopicChangeResult(
                changed=False,
                confidence=0.5,
                reason="Message too short for keyword analysis",
                suggested_action="continue"
            )
        
        # Get keywords from recent history (last 3 messages)
        recent_history = history[-3:] if len(history) >= 3 else history
        history_text = " ".join(recent_history)
        history_keywords = self._extract_keywords(history_text)
        
        if not history_keywords:
            return TopicChangeResult(
                changed=False,
                confidence=0.5,
                reason="No keywords in history",
                suggested_action="continue"
            )
        
        # Calculate overlap
        overlap = current_keywords & history_keywords
        overlap_ratio = len(overlap) / max(len(current_keywords), 1)
        
        logger.debug(f"Keyword overlap: {overlap_ratio:.2f} ({len(overlap)} words)")
        
        if overlap_ratio < self.keyword_overlap_threshold:
            return TopicChangeResult(
                changed=True,
                confidence=1.0 - overlap_ratio,
                reason=f"Low keyword overlap ({overlap_ratio:.0%})",
                suggested_action="reset" if overlap_ratio < 0.1 else "summarize"
            )
        
        return TopicChangeResult(
            changed=False,
            confidence=overlap_ratio,
            reason=f"Good keyword overlap ({overlap_ratio:.0%})",
            suggested_action="continue"
        )
    
    def _check_question_type_change(
        self,
        current_message: str,
        history: List[str]
    ) -> TopicChangeResult:
        """Detect if question type has changed significantly."""
        current_type = self._detect_question_type(current_message)
        
        if not current_type:
            return TopicChangeResult(
                changed=False,
                confidence=0.0,
                reason="Not a recognized question type",
                suggested_action="continue"
            )
        
        # Check last few messages for question type
        recent_types = []
        for msg in history[-3:]:
            qtype = self._detect_question_type(msg)
            if qtype:
                recent_types.append(qtype)
        
        if not recent_types:
            return TopicChangeResult(
                changed=False,
                confidence=0.5,
                reason="No previous questions to compare",
                suggested_action="continue"
            )
        
        # Check if type changed
        if current_type not in recent_types:
            return TopicChangeResult(
                changed=True,
                confidence=0.7,
                reason=f"Question type changed from {recent_types[-1]} to {current_type}",
                suggested_action="summarize"
            )
        
        return TopicChangeResult(
            changed=False,
            confidence=0.8,
            reason=f"Consistent question type: {current_type}",
            suggested_action="continue"
        )
    
    def _check_contextual_coherence(
        self,
        current_message: str,
        history: List[str]
    ) -> TopicChangeResult:
        """Check if message is contextually coherent with history."""
        # Simple check: pronoun references
        pronoun_patterns = [
            r"\b(it|this|that|these|those|they|them|their)\b",
            r"\b(he|she|his|her|him)\b",
            r"\b(there|here)\b",
        ]
        
        has_pronouns = any(
            re.search(pattern, current_message, re.IGNORECASE)
            for pattern in pronoun_patterns
        )
        
        # If message has pronouns but history is empty/short, likely incoherent
        if has_pronouns and len(history) < 2:
            return TopicChangeResult(
                changed=True,
                confidence=0.6,
                reason="Message contains references without context",
                suggested_action="reset"
            )
        
        # Check for follow-up indicators
        followup_patterns = [
            r"\b(also|too|additionally|furthermore|moreover)\b",
            r"\b(and|but|however|although)\b",
            r"\b(why|what about|how about)\b",
        ]
        
        has_followup = any(
            re.search(pattern, current_message, re.IGNORECASE)
            for pattern in followup_patterns
        )
        
        if has_followup:
            return TopicChangeResult(
                changed=False,
                confidence=0.75,
                reason="Message appears to be a follow-up",
                suggested_action="continue"
            )
        
        # Default: assume continuation
        return TopicChangeResult(
            changed=False,
            confidence=0.5,
            reason="No strong indicators of topic change",
            suggested_action="continue"
        )
    
    def _extract_keywords(self, text: str) -> set:
        """Extract significant keywords from text."""
        # Simple keyword extraction
        # Convert to lowercase and extract words
        words = re.findall(r'\b[a-zA-Z]{3,}\b', text.lower())
        
        # Filter out common stop words
        stop_words = {
            'the', 'and', 'for', 'are', 'but', 'not', 'you', 'all', 'can', 'had',
            'her', 'was', 'one', 'our', 'out', 'day', 'get', 'has', 'him', 'his',
            'how', 'its', 'may', 'new', 'now', 'old', 'see', 'two', 'who', 'boy',
            'did', 'she', 'use', 'her', 'way', 'many', 'oil', 'sit', 'set', 'run',
            'eat', 'far', 'sea', 'eye', 'ask', 'own', 'say', 'she', 'try', 'let',
            'put', 'end', 'why', 'turn', 'here', 'show', 'every', 'good', 'me',
            'too', 'any', 'say', 'man', 'try', 'ask', 'end', 'why', 'turn',
            'this', 'that', 'with', 'have', 'from', 'they', 'know', 'want',
            'been', 'good', 'much', 'some', 'time', 'very', 'when', 'come',
            'here', 'just', 'like', 'long', 'make', 'over', 'such', 'take',
            'than', 'them', 'well', 'were', 'what', 'will', 'would', 'there',
            'could', 'other', 'after', 'first', 'never', 'these', 'think',
            'where', 'being', 'every', 'great', 'might', 'shall', 'still',
            'those', 'while', 'should', 'really', 'please', 'thanks', 'thank'
        }
        
        return set(w for w in words if w not in stop_words)
    
    def _detect_question_type(self, message: str) -> Optional[str]:
        """Detect the type of question in the message."""
        message_lower = message.lower()
        
        for qtype, patterns in self._question_patterns.items():
            for pattern in patterns:
                if pattern.search(message_lower):
                    return qtype
        
        return None
    
    def get_topic_summary(self, messages: List[str]) -> str:
        """
        Generate a brief summary of conversation topic.
        
        Args:
            messages: List of messages to summarize
            
        Returns:
            Brief topic description
        """
        if not messages:
            return "Empty conversation"
        
        # Extract most common keywords
        all_text = " ".join(messages)
        keywords = self._extract_keywords(all_text)
        
        # Get top keywords
        word_counts = Counter(
            w for w in re.findall(r'\b[a-zA-Z]{3,}\b', all_text.lower())
            if w in keywords
        )
        
        top_keywords = [word for word, _ in word_counts.most_common(5)]
        
        if top_keywords:
            return f"Topic: {', '.join(top_keywords)}"
        
        return "General conversation"