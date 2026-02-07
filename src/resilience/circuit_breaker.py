# src/resilience/circuit_breaker.py
import time
from enum import Enum
from dataclasses import dataclass

class CircuitBreakerState(Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"

class CircuitBreakerOpenError(Exception):
    pass

@dataclass
class CircuitBreakerConfig:
    failure_threshold: int = 5
    recovery_timeout: float = 30.0

class CircuitBreaker:
    def __init__(self, name: str, failure_threshold: int = 5, recovery_timeout: float = 30.0, config: CircuitBreakerConfig = None):
        self.name = name
        
        # Support passing a Config object OR individual arguments
        if config:
            self.failure_threshold = config.failure_threshold
            self.recovery_timeout = config.recovery_timeout
        else:
            self.failure_threshold = failure_threshold
            self.recovery_timeout = recovery_timeout
        
        self.state = CircuitBreakerState.CLOSED
        self.failures = 0
        self.last_failure_time = 0

    def record_failure(self):
        self.failures += 1
        self.last_failure_time = time.time()
        if self.failures >= self.failure_threshold:
            self.state = CircuitBreakerState.OPEN

    def record_success(self):
        self.failures = 0
        self.state = CircuitBreakerState.CLOSED

    def allow_request(self) -> bool:
        if self.state == CircuitBreakerState.CLOSED:
            return True
        
        if self.state == CircuitBreakerState.OPEN:
            if time.time() - self.last_failure_time > self.recovery_timeout:
                self.state = CircuitBreakerState.HALF_OPEN
                return True
            return False
            
        return True # Half-open allows 1 request to test