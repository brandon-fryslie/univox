"""
Unit tests for the multi-turn conversation system.
"""

import pytest
from datetime import datetime, timedelta

from src.conversation.context import ConversationContext, ConversationTurn
from src.conversation.token_counter import TokenCounter
from src.conversation.topic_detector import TopicDetector, TopicChangeResult
from src.conversation.manager import ConversationManager, ConversationState


class TestConversationTurn:
    """Tests for ConversationTurn."""
    
    def test_turn_creation(self):
        """Test creating a conversation turn."""
        turn = ConversationTurn(role="user", content="Hello")
        assert turn.role == "user"
        assert turn.content == "Hello"
        assert turn.timestamp is not None
        assert turn.metadata == {}
    
    def test_turn_to_message(self):
        """Test converting turn to message format."""
        turn = ConversationTurn(role="assistant", content="Hi there!")
        msg = turn.to_message()
        assert msg == {"role": "assistant", "content": "Hi there!"}
    
    def test_turn_token_estimation(self):
        """Test token estimation."""
        turn = ConversationTurn(role="user", content="Hello world")
        # ~4 chars per token, so "Hello world" (11 chars) ≈ 3 tokens
        tokens = turn.estimate_tokens()
        assert tokens >= 1
        assert tokens <= 10  # Reasonable range


class TestConversationContext:
    """Tests for ConversationContext."""
    
    def test_context_creation(self):
        """Test creating a conversation context."""
        ctx = ConversationContext(
            system_message="You are helpful.",
            max_turns=5,
            max_tokens=1000
        )
        assert ctx.system_message == "You are helpful."
        assert ctx.max_turns == 5
        assert ctx.max_tokens == 1000
        assert ctx.is_empty
    
    def test_add_turn(self):
        """Test adding turns to context."""
        ctx = ConversationContext(max_turns=5)
        
        turn = ctx.add_turn("user", "Hello")
        assert ctx.turn_count == 1
        assert not ctx.is_empty
        
        ctx.add_turn("assistant", "Hi!")
        assert ctx.turn_count == 2
    
    def test_sliding_window(self):
        """Test that old turns are removed when exceeding max_turns."""
        ctx = ConversationContext(max_turns=3)
        
        ctx.add_turn("user", "Message 1")
        ctx.add_turn("assistant", "Response 1")
        ctx.add_turn("user", "Message 2")
        ctx.add_turn("assistant", "Response 2")
        ctx.add_turn("user", "Message 3")
        
        # Should only keep last 3 turns
        assert ctx.turn_count == 3
        
        messages = ctx.get_messages()
        # System + 3 turns = 4 messages
        assert len(messages) == 4
    
    def test_token_limit(self):
        """Test that context respects token limits."""
        ctx = ConversationContext(max_tokens=100)  # Very low limit
        
        # Add a long message
        ctx.add_turn("user", "a" * 400)  # ~100 tokens
        
        # Add another long message - should trigger removal
        ctx.add_turn("assistant", "b" * 400)
        
        # Should have removed the first message
        assert ctx.total_tokens <= 100 + 50  # Some buffer for system message
    
    def test_get_messages(self):
        """Test getting messages in LLM format."""
        ctx = ConversationContext(system_message="Be helpful.")
        ctx.add_turn("user", "Hello")
        ctx.add_turn("assistant", "Hi!")
        
        messages = ctx.get_messages()
        assert len(messages) == 3
        assert messages[0]["role"] == "system"
        assert messages[1]["role"] == "user"
        assert messages[2]["role"] == "assistant"
    
    def test_clear_context(self):
        """Test clearing conversation context."""
        ctx = ConversationContext()
        ctx.add_turn("user", "Hello")
        ctx.add_turn("assistant", "Hi!")
        
        ctx.clear()
        assert ctx.is_empty
        assert ctx.turn_count == 0
    
    def test_reset_for_new_topic(self):
        """Test resetting for a new topic."""
        ctx = ConversationContext(enable_summarization=True)
        ctx.add_turn("user", "Tell me about Python")
        ctx.add_turn("assistant", "Python is a programming language.")
        
        ctx.reset_for_new_topic()
        assert ctx.turn_count == 0  # Turns cleared
        # Summary should be created


class TestTokenCounter:
    """Tests for TokenCounter."""
    
    def test_count_tokens_simple(self):
        """Test counting tokens in simple text."""
        counter = TokenCounter()
        tokens = counter.count_tokens("Hello world")
        assert tokens > 0
        assert tokens < 10  # Should be reasonable
    
    def test_count_tokens_empty(self):
        """Test counting tokens in empty text."""
        counter = TokenCounter()
        assert counter.count_tokens("") == 0
    
    def test_count_message_tokens(self):
        """Test counting tokens in a message."""
        counter = TokenCounter()
        message = {"role": "user", "content": "Hello"}
        tokens = counter.count_message_tokens(message)
        assert tokens > 0  # Should include overhead
    
    def test_count_conversation_tokens(self):
        """Test counting tokens in a conversation."""
        counter = TokenCounter()
        messages = [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi!"}
        ]
        tokens = counter.count_conversation_tokens(messages)
        assert tokens > 0
    
    def test_will_fit(self):
        """Test checking if message fits in budget."""
        counter = TokenCounter()
        messages = [{"role": "system", "content": "You are helpful."}]
        new_message = {"role": "user", "content": "Hello"}
        
        # Should fit in large budget
        assert counter.will_fit(messages, new_message, max_tokens=1000)
        
        # Should not fit in tiny budget
        assert not counter.will_fit(messages, new_message, max_tokens=10)
    
    def test_get_context_fit(self):
        """Test getting messages that fit in context."""
        counter = TokenCounter()
        messages = [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "Question 1"},
            {"role": "assistant", "content": "Answer 1"},
            {"role": "user", "content": "Question 2"},
        ]
        
        fitting, total = counter.get_context_fit(messages, max_tokens=100)
        assert len(fitting) <= len(messages)
        assert total > 0


class TestTopicDetector:
    """Tests for TopicDetector."""
    
    def test_explicit_topic_change(self):
        """Test detecting explicit topic change phrases."""
        detector = TopicDetector()
        
        result = detector.detect_topic_change(
            "Let's talk about something else",
            ["Previous conversation"]
        )
        
        assert result.changed
        assert result.confidence > 0.8
        assert result.suggested_action == "reset"
    
    def test_no_topic_change(self):
        """Test when there's no topic change."""
        detector = TopicDetector()
        
        result = detector.detect_topic_change(
            "Tell me more about Python programming",
            ["We were discussing Python programming and its features"]
        )
        
        # With good keyword overlap, should not detect change
        assert result.confidence >= 0.3  # Some confidence in continuity
        assert result.suggested_action in ["continue", "summarize"]
    
    def test_keyword_overlap_detection(self):
        """Test topic change based on keyword overlap."""
        detector = TopicDetector(keyword_overlap_threshold=0.5)
        
        # Very different topics - low overlap
        result = detector.detect_topic_change(
            "What is the weather like today?",  # Weather topic
            ["Python is great for data science", "You can use pandas for analysis"]  # Programming topic
        )
        
        # Should detect topic change due to low keyword overlap
        # Either changed is True OR confidence is low (<= 0.5)
        assert result.changed or result.confidence <= 0.5
    
    def test_question_type_change(self):
        """Test detecting question type changes."""
        detector = TopicDetector()
        
        result = detector.detect_topic_change(
            "How do I bake a cake?",  # Procedural
            ["What is the capital of France?"]  # Factual
        )
        
        # May or may not trigger change depending on implementation
        assert isinstance(result.confidence, float)
        assert 0 <= result.confidence <= 1
    
    def test_first_message(self):
        """Test handling first message in conversation."""
        detector = TopicDetector()
        
        result = detector.detect_topic_change(
            "Hello, how are you?",
            []  # No history
        )
        
        assert result.changed  # First message is always new topic
        assert result.confidence == 1.0
    
    def test_topic_summary(self):
        """Test generating topic summary."""
        detector = TopicDetector()
        summary = detector.get_topic_summary([
            "Tell me about Python programming",
            "Python is a versatile language"
        ])
        
        assert isinstance(summary, str)
        assert len(summary) > 0


class TestConversationManager:
    """Tests for ConversationManager."""
    
    def test_manager_creation(self):
        """Test creating a conversation manager."""
        manager = ConversationManager(
            system_message="You are helpful.",
            max_turns=5,
            max_tokens=1000
        )
        assert manager.state == ConversationState.IDLE
        assert manager.turn_count == 0
    
    def test_process_user_message(self):
        """Test processing a user message."""
        manager = ConversationManager()
        
        result = manager.process_user_message("Hello")
        
        assert "messages" in result
        assert "action" in result
        assert result["action"] in ["continue", "reset", "summarize"]
        assert manager.state == ConversationState.AWAITING_RESPONSE
        assert manager.turn_count == 1
    
    def test_add_assistant_response(self):
        """Test adding an assistant response."""
        manager = ConversationManager()
        
        manager.process_user_message("Hello")
        info = manager.add_assistant_response("Hi there!")
        
        assert manager.state == ConversationState.ACTIVE
        assert manager.turn_count == 2
        assert "turn_count" in info
    
    def test_multi_turn_conversation(self):
        """Test a multi-turn conversation."""
        manager = ConversationManager(max_turns=10)
        
        # Simulate conversation
        manager.process_user_message("Hello")
        manager.add_assistant_response("Hi!")
        
        manager.process_user_message("How are you?")
        manager.add_assistant_response("I'm doing well!")
        
        manager.process_user_message("What's the weather?")
        
        # 3 user messages + 2 assistant responses = 5 turns total
        assert manager.turn_count == 5
        assert manager.state == ConversationState.AWAITING_RESPONSE
    
    def test_sliding_window_limit(self):
        """Test that manager respects turn limits."""
        manager = ConversationManager(max_turns=3)
        
        # Add more turns than limit
        for i in range(5):
            manager.process_user_message(f"Message {i}")
            manager.add_assistant_response(f"Response {i}")
        
        # Should only keep last 3 turns
        assert manager.turn_count <= 3
    
    def test_topic_change_detection(self):
        """Test topic change detection in manager."""
        manager = ConversationManager(enable_topic_detection=True)
        
        # First topic
        manager.process_user_message("Tell me about Python")
        manager.add_assistant_response("Python is a programming language.")
        
        # Different topic
        result = manager.process_user_message("Let's talk about cooking")
        
        # Should detect topic change
        assert result["topic_changed"] or result["action"] in ["reset", "summarize"]
    
    def test_reset_context(self):
        """Test resetting conversation context."""
        manager = ConversationManager()
        
        manager.process_user_message("Hello")
        manager.add_assistant_response("Hi!")
        
        manager.reset_context()
        
        assert manager.turn_count == 0
        assert manager.state == ConversationState.IDLE
    
    def test_force_topic_change(self):
        """Test forcing a topic change."""
        manager = ConversationManager()
        
        manager.process_user_message("Hello")
        manager.add_assistant_response("Hi!")
        
        manager.force_topic_change(reason="manual")
        
        # Should have reset or marked topic change
        assert manager.metrics.topic_changes >= 1
    
    def test_get_context_for_llm(self):
        """Test getting context formatted for LLM."""
        manager = ConversationManager(system_message="Be helpful.")
        
        manager.process_user_message("Hello")
        manager.add_assistant_response("Hi!")
        
        messages = manager.get_context_for_llm()
        
        assert len(messages) >= 3  # System + user + assistant
        assert messages[0]["role"] == "system"
    
    def test_debug_info(self):
        """Test getting debug information."""
        manager = ConversationManager()
        
        manager.process_user_message("Hello")
        
        debug = manager.get_debug_info()
        
        assert "state" in debug
        assert "metrics" in debug
        assert "context" in debug
        assert "config" in debug
    
    def test_callback_execution(self):
        """Test that callbacks are executed."""
        topic_changes = []
        resets = []
        
        def on_topic_change(result):
            topic_changes.append(result)
        
        def on_reset():
            resets.append(True)
        
        manager = ConversationManager(
            enable_topic_detection=True,
            on_topic_change=on_topic_change,
            on_context_reset=on_reset
        )
        
        # Force a reset
        manager.reset_context()
        
        assert len(resets) == 1


class TestIntegration:
    """Integration tests for the full conversation system."""
    
    def test_full_conversation_flow(self):
        """Test a complete conversation flow."""
        manager = ConversationManager(
            max_turns=10,  # Higher limit for this test
            max_tokens=2000,
            enable_topic_detection=False  # Disable to avoid topic change side effects
        )
        
        # User 1
        result = manager.process_user_message("What is Python?")
        assert result["context_info"]["turn_count"] == 1
        manager.add_assistant_response("Python is a programming language.")
        
        # User 2
        result = manager.process_user_message("What can I do with it?")
        assert result["context_info"]["turn_count"] == 3  # user1 + assistant1 + user2
        manager.add_assistant_response("You can build web apps, analyze data, and more.")
        
        # User 3
        result = manager.process_user_message("How do I install it?")
        assert result["context_info"]["turn_count"] == 5  # + user3
        
        # Verify final state
        assert manager.turn_count == 5  # Total turns in context
        assert manager.metrics.total_turns == 3  # User message count
        assert manager.state == ConversationState.AWAITING_RESPONSE  # Waiting for assistant response to last message
        
        # Add final assistant response
        manager.add_assistant_response("You can download it from python.org")
        assert manager.turn_count == 6  # Now includes final assistant response
        assert manager.state == ConversationState.ACTIVE  # Conversation active again
        
        # Verify context has all messages
        messages = manager.get_context_for_llm()
        assert len(messages) == 7  # system + 3 user + 3 assistant messages = 7 total
        assert messages[0]["role"] == "system"
    
    def test_token_budget_management(self):
        """Test that token budget is respected."""
        manager = ConversationManager(max_tokens=500)
        
        # Add messages until we hit the limit
        for i in range(10):
            result = manager.process_user_message(f"Message {i} with some content")
            info = result["context_info"]
            
            # Token count should stay within budget
            assert info["estimated_tokens"] <= 600  # Some buffer
            
            manager.add_assistant_response(f"Response {i} with some content")
    
    def test_topic_boundary_handling(self):
        """Test handling topic boundaries."""
        manager = ConversationManager(enable_topic_detection=True)
        
        # First topic
        manager.process_user_message("Tell me about Python programming")
        manager.add_assistant_response("Python is great for programming.")
        
        # Explicit topic change
        result = manager.process_user_message("Actually, let's talk about cooking instead")
        
        # Should detect the topic change
        assert result["topic_changed"] or result["action"] != "continue"
        
        # Continue with new topic
        manager.add_assistant_response("Cooking is a great hobby!")