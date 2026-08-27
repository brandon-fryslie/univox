"""
Circuit Breaker Pattern Implementation

Prevents cascading failures by temporarily rejecting requests
to failing services, allowing them time to recover.
"""

import asyncio
import time
import logging
from enum import Enum, auto
from dataclasses import dataclass
from typing import Callable, Optional, Any

logger = logging.getLogger(__name__)


class CircuitState(Enum):
    """Circuit breaker states"""
    CLOSED = auto()      # Normal operation - requests pass through
    OPEN = auto()        # Failing - requests are rejected
    HALF_OPEN = auto()   # Testing - limited requests allowed


@dataclass
class CircuitBreakerConfig:
    """Configuration for circuit breaker"""
    failure_threshold: int = 5           # Failures before opening
    recovery_timeout: float = 30.0       # Seconds before half-open
    half_open_max_calls: int = 3         # Test calls in half-open
    success_threshold: int = 2           # Successes to close
    
    def __post_init__(self):
        if self.failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if self.recovery_timeout <= 0:
            raise ValueError("recovery_timeout must be > 0")


class CircuitBreakerOpenError(Exception):
    """Raised when circuit breaker is open"""
    pass


class CircuitBreaker:
    """
    Circuit breaker for protecting external service calls.
    
    Example:
        >>> cb = CircuitBreaker("tts_service")
        >>> try:
        ...     result = await cb.call(my_async_function, arg1, arg2)
        ... except CircuitBreakerOpenError:
        ...     # Use fallback
        ...     pass
    """
    
    def __init__(self, name: str, config: Optional[CircuitBreakerConfig] = None, **kwargs):
        self.name = name
        self.config = config or CircuitBreakerConfig(**kwargs)
        self.state = CircuitState.CLOSED
        self.failures = 0
        self.successes = 0
        self.last_failure_time: Optional[float] = None
        self._half_open_calls = 0
        self._lock = asyncio.Lock()
        
        # Metrics
        self.total_calls = 0
        self.total_failures = 0
        self.total_successes = 0
        self.total_rejections = 0
    
    @property
    def current_state(self) -> str:
        return self.state.name.lower()
    
    async def call(self, func: Callable, *args, **kwargs) -> Any:
        """
        Execute function with circuit breaker protection.
        
        Args:
            func: Async function to call
            *args: Positional arguments
            **kwargs: Keyword arguments
            
        Returns:
            Result from func
            
        Raises:
            CircuitBreakerOpenError: If circuit is open
            Exception: Original exception from func
        """
        async with self._lock:
            self.total_calls += 1
            
            # Check if we should attempt reset
            if self.state == CircuitState.OPEN:
                if self._should_attempt_reset():
                    logger.info(f"[{self.name}] Circuit entering HALF_OPEN state")
                    self.state = CircuitState.HALF_OPEN
                    self.successes = 0
                    self._half_open_calls = 0
                else:
                    self.total_rejections += 1
                    raise CircuitBreakerOpenError(
                        f"Circuit '{self.name}' is OPEN"
                    )
            
            # Limit half-open calls
            if self.state == CircuitState.HALF_OPEN:
                if self._half_open_calls >= self.config.half_open_max_calls:
                    self.total_rejections += 1
                    raise CircuitBreakerOpenError(
                        f"Circuit '{self.name}' is HALF_OPEN (max calls reached)"
                    )
                self._half_open_calls += 1
        
        # Execute outside lock
        try:
            result = await func(*args, **kwargs)
            await self._on_success()
            return result
        except Exception as e:
            await self._on_failure()
            raise
    
    def _should_attempt_reset(self) -> bool:
        """Check if enough time has passed to try recovery"""
        if self.last_failure_time is None:
            return True
        elapsed = time.time() - self.last_failure_time
        return elapsed >= self.config.recovery_timeout
    
    async def _on_success(self):
        """Handle successful call"""
        async with self._lock:
            self.total_successes += 1
            
            if self.state == CircuitState.HALF_OPEN:
                self.successes += 1
                if self.successes >= self.config.success_threshold:
                    logger.info(f"[{self.name}] Circuit CLOSED (recovered)")
                    self.state = CircuitState.CLOSED
                    self.failures = 0
                    self.successes = 0
            else:
                # Gradually reduce failure count on success
                self.failures = max(0, self.failures - 1)
    
    async def _on_failure(self):
        """Handle failed call"""
        async with self._lock:
            self.total_failures += 1
            self.failures += 1
            self.last_failure_time = time.time()
            
            if self.state == CircuitState.HALF_OPEN:
                logger.warning(f"[{self.name}] Circuit OPEN (half-open test failed)")
                self.state = CircuitState.OPEN
            elif self.failures >= self.config.failure_threshold:
                logger.warning(
                    f"[{self.name}] Circuit OPEN ({self.failures} failures)"
                )
                self.state = CircuitState.OPEN
    
    def get_metrics(self) -> dict:
        """Get circuit breaker metrics"""
        return {
            "name": self.name,
            "state": self.current_state,
            "failures": self.failures,
            "successes": self.successes,
            "total_calls": self.total_calls,
            "total_failures": self.total_failures,
            "total_successes": self.total_successes,
            "total_rejections": self.total_rejections,
            "last_failure_time": self.last_failure_time,
            "config": {
                "failure_threshold": self.config.failure_threshold,
                "recovery_timeout": self.config.recovery_timeout,
            }
        }
    
    async def force_open(self):
        """Manually open the circuit"""
        async with self._lock:
            self.state = CircuitState.OPEN
            self.last_failure_time = time.time()
            logger.warning(f"[{self.name}] Circuit manually OPENED")
    
    async def force_close(self):
        """Manually close the circuit"""
        async with self._lock:
            self.state = CircuitState.CLOSED
            self.failures = 0
            self.successes = 0
            logger.info(f"[{self.name}] Circuit manually CLOSED")


class CircuitBreakerRegistry:
    """Registry for managing multiple circuit breakers"""
    
    def __init__(self):
        self._breakers: dict[str, CircuitBreaker] = {}
    
    def get_or_create(
        self,
        name: str,
        config: Optional[CircuitBreakerConfig] = None,
        **kwargs
    ) -> CircuitBreaker:
        """Get existing or create new circuit breaker"""
        if name not in self._breakers:
            self._breakers[name] = CircuitBreaker(name, config, **kwargs)
        return self._breakers[name]
    
    def get(self, name: str) -> Optional[CircuitBreaker]:
        """Get circuit breaker by name"""
        return self._breakers.get(name)
    
    def get_all_metrics(self) -> dict[str, dict]:
        """Get metrics for all circuit breakers"""
        return {name: cb.get_metrics() for name, cb in self._breakers.items()}
    
    async def reset_all(self):
        """Reset all circuit breakers to closed state"""
        for cb in self._breakers.values():
            await cb.force_close()


# Global registry instance
_registry = CircuitBreakerRegistry()


def get_circuit_breaker(
    name: str,
    config: Optional[CircuitBreakerConfig] = None,
    **kwargs
) -> CircuitBreaker:
    """Get or create circuit breaker from global registry"""
    return _registry.get_or_create(name, config, **kwargs)
