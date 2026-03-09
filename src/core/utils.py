"""Utility functions for timestamped logging."""
import os
import time

# Log levels (severity order: lowest to highest)
DEBUG = "DEBUG"
INFO = "INFO"
WARNING = "WARNING"
ERROR = "ERROR"
SUCCESS = "SUCCESS"

# Log level hierarchy for filtering
LOG_LEVEL_HIERARCHY = {
    DEBUG: 0,
    INFO: 1,
    WARNING: 2,
    ERROR: 3,
    SUCCESS: 4,  # Treat SUCCESS as high priority (always show)
}

# Read LOG_LEVEL from environment, default to INFO
_CONFIGURED_LOG_LEVEL = os.getenv("LOG_LEVEL", INFO).upper()

# Validate the configured log level
if _CONFIGURED_LOG_LEVEL not in LOG_LEVEL_HIERARCHY:
    _CONFIGURED_LOG_LEVEL = INFO

def get_timestamp():
    """Get current timestamp as HH:MM:SS."""
    return time.strftime("%H:%M:%S")

def log_print(message, level: str = INFO):
    """Print a message with a timestamp and log level prefix.
    
    Logs are filtered based on the LOG_LEVEL environment variable.
    Messages with severity >= configured level will be printed.
    SUCCESS messages are always printed regardless of level.
    
    Args:
        message: The message to print
        level: Log level (DEBUG, INFO, WARNING, ERROR, SUCCESS). Defaults to INFO.
    """
    # Check if the message should be logged
    message_priority = LOG_LEVEL_HIERARCHY.get(level, INFO) or 0
    configured_priority = LOG_LEVEL_HIERARCHY.get(_CONFIGURED_LOG_LEVEL, INFO) or 1
    
    # SUCCESS messages are always shown, others follow hierarchy
    if level != SUCCESS and message_priority < configured_priority:
        return
    
    print(f"[{get_timestamp()}] [{level}] {message}")