"""
Bulkhead Pattern Implementation

Isolates failures by limiting concurrent operations per resource,
preventing resource exhaustion and cascade failures.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Optional, Any

logger = logging.getLogger(__name__)


@dataclass
class BulkheadConfig:
    """Configuration for bulkhead isolation"""
    max_concurrent: int = 10       # Max simultaneous operations
    max_queue: int = 100           # Max waiting operations
    queue_timeout: float = 30.0    # Seconds to wait for queue slot
    
    def __post_init__(self):
        if self.max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        if self.max_queue < 0:
            raise ValueError("max_queue must be >= 0")


class BulkheadFullError(Exception):
    """Raised when bulkhead queue is full"""
    pass


class BulkheadTimeoutError(Exception):
    """Raised when waiting for bulkhead slot times out"""
    pass


class Bulkhead:
    """
    Bulkhead pattern for resource isolation.
    
    Limits concurrent operations to prevent resource exhaustion
    and provides queueing for additional requests.
    
    Example:
        >>> bulkhead = Bulkhead("tts_service", max_concurrent=5)
        >>> try:
        ...     result = await bulkhead.execute(my_coroutine())
        ... except BulkheadFullError:
        ...     # Handle overload
        ...     pass
    """
    
    def __init__(self, name: str, config: Optional[BulkheadConfig] = None, **kwargs):
        self.name = name
        self.config = config or BulkheadConfig(**kwargs)
        
        # Semaphores for concurrency control
        self._execution_slots = asyncio.Semaphore(self.config.max_concurrent)
        self._queue_slots = asyncio.Semaphore(self.config.max_queue)
        
        # Metrics
        self._active_count = 0
        self._queued_count = 0
        self._total_executed = 0
        self._total_rejected = 0
        self._total_timeouts = 0
        self._lock = asyncio.Lock()
    
    @property
    def active_count(self) -> int:
        """Current number of active operations"""
        return self._active_count
    
    @property
    def queued_count(self) -> int:
        """Current number of queued operations"""
        return self._queued_count
    
    @property
    def utilization(self) -> float:
        """Current utilization ratio (0.0 - 1.0)"""
        return self._active_count / self.config.max_concurrent
    
    async def execute(self, coro) -> Any:
        """
        Execute coroutine with bulkhead protection.
        
        Args:
            coro: Coroutine to execute
            
        Returns:
            Result from coroutine
            
        Raises:
            BulkheadFullError: If queue is full
            BulkheadTimeoutError: If queue wait times out
            Exception: Original exception from coroutine
        """
        # The queue is a waiting room, not the room itself. A caller holds a queue
        # slot only while it waits for an execution slot and gives it up the moment
        # it starts running, so capacity is max_concurrent running plus max_queue
        # waiting. Holding both for the whole call would cap total in-flight work at
        # max_queue and leave max_concurrent unreachable whenever max_queue is the
        # smaller of the two - the limit that is supposed to do the work.
        acquired = await self._acquire_queue_slot()
        if not acquired:
            self._total_rejected += 1
            raise BulkheadFullError(
                f"Bulkhead '{self.name}' queue full "
                f"(max_queue={self.config.max_queue})"
            )

        try:
            exec_acquired = await self._acquire_execution_slot()
        finally:
            # Left the waiting room either way: admitted, or timed out waiting.
            self._queue_slots.release()
            async with self._lock:
                self._queued_count -= 1

        if not exec_acquired:
            self._total_timeouts += 1
            raise BulkheadTimeoutError(
                f"Bulkhead '{self.name}' queue timeout "
                f"(timeout={self.config.queue_timeout}s)"
            )

        try:
            return await coro
        finally:
            self._execution_slots.release()
            async with self._lock:
                self._active_count -= 1
    
    async def _acquire_queue_slot(self) -> bool:
        """Try to acquire a queue slot without blocking"""
        # Use non-blocking semaphore acquire
        if self._queue_slots.locked():
            # All queue slots are in use
            return False
        await self._queue_slots.acquire()
        async with self._lock:
            self._queued_count += 1
        return True
    
    async def _acquire_execution_slot(self) -> bool:
        """Wait for execution slot with timeout"""
        try:
            await asyncio.wait_for(
                self._execution_slots.acquire(),
                timeout=self.config.queue_timeout
            )
            async with self._lock:
                self._active_count += 1
                self._total_executed += 1
            return True
        except asyncio.TimeoutError:
            return False
    
    def get_metrics(self) -> dict:
        """Get bulkhead metrics"""
        return {
            "name": self.name,
            "active": self._active_count,
            "queued": self._queued_count,
            "utilization": self.utilization,
            "max_concurrent": self.config.max_concurrent,
            "max_queue": self.config.max_queue,
            "total_executed": self._total_executed,
            "total_rejected": self._total_rejected,
            "total_timeouts": self._total_timeouts,
        }


class BulkheadRegistry:
    """Registry for managing multiple bulkheads"""
    
    def __init__(self):
        self._bulkheads: dict[str, Bulkhead] = {}
    
    def get_or_create(
        self,
        name: str,
        config: Optional[BulkheadConfig] = None,
        **kwargs
    ) -> Bulkhead:
        """Get existing or create new bulkhead"""
        if name not in self._bulkheads:
            self._bulkheads[name] = Bulkhead(name, config, **kwargs)
        return self._bulkheads[name]
    
    def get(self, name: str) -> Optional[Bulkhead]:
        """Get bulkhead by name"""
        return self._bulkheads.get(name)
    
    def get_all_metrics(self) -> dict[str, dict]:
        """Get metrics for all bulkheads"""
        return {name: bh.get_metrics() for name, bh in self._bulkheads.items()}


# Global registry instance
_registry = BulkheadRegistry()


def get_bulkhead(
    name: str,
    config: Optional[BulkheadConfig] = None,
    **kwargs
) -> Bulkhead:
    """Get or create bulkhead from global registry"""
    return _registry.get_or_create(name, config, **kwargs)
