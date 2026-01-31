"""
Resilience Patterns for Univox

Provides circuit breaker, bulkhead, and retry patterns for
fault-tolerant service communication.
"""

from .circuit_breaker import CircuitBreaker, CircuitBreakerConfig, CircuitBreakerOpenError
from .bulkhead import Bulkhead, BulkheadConfig, BulkheadFullError
from .retry import RetryConfig, retry_with_backoff, RetryExhaustedError

__all__ = [
    "CircuitBreaker",
    "CircuitBreakerConfig", 
    "CircuitBreakerOpenError",
    "Bulkhead",
    "BulkheadConfig",
    "BulkheadFullError",
    "RetryConfig",
    "retry_with_backoff",
    "RetryExhaustedError",
]
