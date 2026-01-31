"""
Retry Pattern with Exponential Backoff

Provides configurable retry logic with exponential backoff,
jitter, and circuit breaker integration.
"""

import asyncio
import logging
import random
from dataclasses import dataclass
from typing import Callable, Optional, Type, Union, Tuple
from functools import wraps

logger = logging.getLogger(__name__)


@dataclass
class RetryConfig:
    """Configuration for retry behavior"""
    max_attempts: int = 3
    base_delay: float = 1.0           # Initial delay in seconds
    max_delay: float = 60.0           # Maximum delay cap
    exponential_base: float = 2.0     # Exponential multiplier
    jitter: bool = True               # Add random jitter
    jitter_max: float = 1.0           # Max jitter in seconds
    retryable_exceptions: Tuple[Type[Exception], ...] = (
        ConnectionError,
        TimeoutError,
        asyncio.TimeoutError,
    )
    
    def __post_init__(self):
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if self.base_delay <= 0:
            raise ValueError("base_delay must be > 0")


class RetryExhaustedError(Exception):
    """Raised when all retry attempts are exhausted"""
    
    def __init__(self, message: str, last_exception: Optional[Exception] = None):
        super().__init__(message)
        self.last_exception = last_exception


async def retry_with_backoff(
    func: Callable,
    config: Optional[RetryConfig] = None,
    *args,
    **kwargs
) -> any:
    """
    Execute function with retry and exponential backoff.
    
    Args:
        func: Async function to retry
        config: Retry configuration
        *args: Positional arguments for func
        **kwargs: Keyword arguments for func
        
    Returns:
        Result from func
        
    Raises:
        RetryExhaustedError: If all attempts fail
        Exception: Non-retryable exception from func
    """
    config = config or RetryConfig()
    last_exception = None
    
    for attempt in range(1, config.max_attempts + 1):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            last_exception = e
            
            # Check if exception is retryable
            if not isinstance(e, config.retryable_exceptions):
                logger.debug(f"Non-retryable exception: {e}")
                raise
            
            # Don't retry on last attempt
            if attempt == config.max_attempts:
                break
            
            # Calculate delay with exponential backoff
            delay = min(
                config.base_delay * (config.exponential_base ** (attempt - 1)),
                config.max_delay
            )
            
            # Add jitter to prevent thundering herd
            if config.jitter:
                jitter = random.uniform(0, config.jitter_max)
                delay += jitter
            
            logger.warning(
                f"Attempt {attempt}/{config.max_attempts} failed: {e}. "
                f"Retrying in {delay:.2f}s..."
            )
            
            await asyncio.sleep(delay)
    
    # All attempts exhausted
    raise RetryExhaustedError(
        f"All {config.max_attempts} attempts failed",
        last_exception
    )


def retry(
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    retryable_exceptions: Optional[Tuple[Type[Exception], ...]] = None
):
    """
    Decorator for adding retry logic to async functions.
    
    Args:
        max_attempts: Maximum retry attempts
        base_delay: Initial delay between retries
        max_delay: Maximum delay cap
        retryable_exceptions: Tuple of exceptions to retry on
        
    Example:
        >>> @retry(max_attempts=5, base_delay=2.0)
        ... async def fetch_data():
        ...     return await http_client.get("/api/data")
    """
    config = RetryConfig(
        max_attempts=max_attempts,
        base_delay=base_delay,
        max_delay=max_delay,
        retryable_exceptions=retryable_exceptions or RetryConfig.retryable_exceptions
    )
    
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args, **kwargs):
            return await retry_with_backoff(func, config, *args, **kwargs)
        return wrapper
    return decorator


class RetryStats:
    """Statistics for retry operations"""
    
    def __init__(self):
        self.total_attempts = 0
        self.total_successes = 0
        self.total_failures = 0
        self.total_retries = 0
    
    def record_attempt(self):
        self.total_attempts += 1
    
    def record_success(self, retries: int = 0):
        self.total_successes += 1
        self.total_retries += retries
    
    def record_failure(self):
        self.total_failures += 1
    
    @property
    def success_rate(self) -> float:
        if self.total_attempts == 0:
            return 0.0
        return self.total_successes / self.total_attempts
    
    @property
    def average_retries(self) -> float:
        if self.total_successes == 0:
            return 0.0
        return self.total_retries / self.total_successes
    
    def to_dict(self) -> dict:
        return {
            "total_attempts": self.total_attempts,
            "total_successes": self.total_successes,
            "total_failures": self.total_failures,
            "total_retries": self.total_retries,
            "success_rate": self.success_rate,
            "average_retries": self.average_retries,
        }
