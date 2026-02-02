"""Utility functions for timestamped logging."""
import time

def get_timestamp():
    """Get current timestamp as HH:MM:SS."""
    return time.strftime("%H:%M:%S")

def log_print(message):
    """Print a message with a timestamp prefix."""
    print(f"[{get_timestamp()}] {message}")