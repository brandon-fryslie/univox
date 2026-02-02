# Multi-Turn Conversation System

This document describes the multi-turn conversation system implemented for Univox, which provides intelligent context management to prevent confusing the LLM while maintaining conversation history.

## Overview

The conversation system replaces the previous behavior of clearing ALL context when the PTT button is pressed. Instead, it uses a sophisticated approach that:

1. **Maintains recent conversation turns** using a sliding window
2. **Counts tokens** to stay within LLM limits
3. **Detects topic changes** to reset context when appropriate
4. **Tracks conversation state** for better flow management

## Architecture

### Core Components

```
src/conversation/
├── __init__.py              # Package exports
├── context.py               # ConversationContext, ConversationTurn
├── token_counter.py         # TokenCounter
├── topic_detector.py        # TopicDetector
└── manager.py               # ConversationManager (main API)
```

### Integration

```
src/custom_services/
└── conversation_processor.py  # Pipecat integration
```

## Features

### 1. Sliding Window Context Management

- Keeps the last N conversation turns (configurable, default: 5)
- Automatically removes oldest turns when limit exceeded
- Preserves system message across resets

### 2. Token-Based Limiting

- Estimates token count for conversation content
- Automatically removes turns when approaching token limit
- Reserves tokens for LLM response

### 3. Topic Change Detection

Detects topic changes using multiple strategies:

- **Explicit markers**: "Let's talk about something else", "Changing subject"
- **Keyword overlap**: Low overlap suggests topic change
- **Question type**: Switching from factual to procedural questions
- **Contextual coherence**: Pronoun references without context

### 4. Conversation State Tracking

States:
- `IDLE`: No active conversation
- `ACTIVE`: Conversation in progress
- `AWAITING_RESPONSE`: Waiting for LLM response
- `TOPIC_CHANGED`: Topic change detected
- `RESET_NEEDED`: Context needs reset

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `CONVERSATION_MAX_TURNS` | 5 | Maximum conversation turns to keep |
| `CONVERSATION_MAX_TOKENS` | 2000 | Maximum tokens in context |
| `CONVERSATION_TOPIC_DETECTION` | true | Enable topic change detection |
| `CONVERSATION_SUMMARIZATION` | true | Enable context summarization |
| `CONVERSATION_IDLE_TIMEOUT` | 300 | Seconds before idle timeout |
| `PTT_RESETS_ALL` | false | If true, PTT clears all context (legacy mode) |

### Settings Class

```python
from src.config.settings import Settings, ConversationConfig

settings = Settings.from_env()
print(settings.conversation.max_turns)  # 5
print(settings.conversation.enable_topic_detection)  # True
```

## Usage

### Basic Usage

```python
from src.conversation.manager import ConversationManager

manager = ConversationManager(
    system_message="You are a helpful assistant.",
    max_turns=5,
    max_tokens=2000,
    enable_topic_detection=True
)

# Process user message
result = manager.process_user_message("Hello!")
messages = result["messages"]  # Get messages for LLM

# Add assistant response
manager.add_assistant_response("Hi there!")

# Get current context
messages = manager.get_context_for_llm()
```

### With Pipecat Pipeline

```python
from src.custom_services.conversation_processor import MultiTurnConversationProcessor

conversation_processor = MultiTurnConversationProcessor(
    system_message="You are Univox.",
    max_turns=5,
    enable_topic_detection=True,
    ptt_resets_context=False  # Smart reset mode
)

pipeline = Pipeline([
    transport.input(),
    stt,
    reset_processor,           # Handle PTT
    conversation_processor,    # Manage context
    context_aggregator,
    llm,
    response_aggregator,
    tts,
])
```

## Topic Detection

### How It Works

The topic detector analyzes each user message and returns:

```python
{
    "changed": True/False,           # Whether topic changed
    "confidence": 0.0-1.0,           # Confidence level
    "reason": "...",                  # Human-readable reason
    "suggested_action": "reset"       # "continue", "reset", or "summarize"
}
```

### Actions

- **continue**: Keep current context
- **reset**: Clear all conversation history
- **summarize**: Keep summary of old context, start fresh

### Example

```python
# First conversation
manager.process_user_message("Tell me about Python")
manager.add_assistant_response("Python is a programming language...")

# Topic change detected
result = manager.process_user_message("Let's talk about cooking")
# result["topic_changed"] = True
# result["suggested_action"] = "reset"

# Context is automatically managed
```

## PTT Behavior

### Smart Mode (Default)

When PTT is pressed:
1. Check if there's active conversation
2. If yes, mark topic boundary (keep summary)
3. If no, start fresh

### Legacy Mode

Set `PTT_RESETS_ALL=true` to restore old behavior:
- PTT clears ALL context
- Each conversation turn starts fresh

## Testing

Run the test suite:

```bash
uv run pytest tests/unit/test_conversation.py -v
```

Tests cover:
- Conversation turn management
- Sliding window behavior
- Token counting
- Topic detection
- Integration scenarios

## Metrics

The conversation manager tracks:

- `total_turns`: Total user messages processed
- `total_tokens_used`: Estimated tokens used
- `topic_changes`: Number of topic changes detected
- `context_resets`: Number of context resets
- `duration_seconds`: Conversation duration
- `idle_seconds`: Time since last activity

Access via:

```python
debug_info = manager.get_debug_info()
print(debug_info["metrics"])
```

## Best Practices

1. **Set appropriate max_turns**: 3-5 for short interactions, 10+ for complex conversations
2. **Monitor token usage**: Keep max_tokens below LLM context limit
3. **Enable topic detection**: Helps prevent confusing the LLM
4. **Use summarization**: Preserves context across topic changes
5. **Handle idle timeouts**: Automatically resets after period of inactivity

## Troubleshooting

### Context Not Being Maintained

Check:
- `PTT_RESETS_ALL` is not set to `true`
- `enable_sliding_window` is `true`
- `max_turns` is greater than 1

### Topic Changes Not Detected

Check:
- `enable_topic_detection` is `true`
- `topic_change_threshold` is appropriate (0.5-0.8)

### Token Limit Exceeded

Solutions:
- Reduce `max_turns`
- Reduce `max_tokens`
- Increase `token_reserve`

## Future Enhancements

Potential improvements:

1. **Semantic similarity**: Use embeddings for better topic detection
2. **Smart summarization**: Use LLM to generate better summaries
3. **Conversation branching**: Support multiple conversation threads
4. **Persistence**: Save/restore conversation state
5. **User preferences**: Learn user conversation patterns