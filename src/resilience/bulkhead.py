import asyncio
import logging
from dataclasses import dataclass
from typing import Optional, Any

logger = logging.getLogger(__name__)

@dataclass
class BulkheadConfig:
    max_concurrent: int = 10
    max_queue: int = 100
    queue_timeout: float = 30.0
    
    def __post_init__(self):
        if self.max_concurrent < 1: raise ValueError("max_concurrent must be >= 1")
        if self.max_queue < 0: raise ValueError("max_queue must be >= 0")

class BulkheadFullError(Exception): pass
class BulkheadTimeoutError(Exception): pass

class Bulkhead:
    def __init__(self, name: str, config: Optional[BulkheadConfig] = None, **kwargs):
        self.name = name
        self.config = config or BulkheadConfig(**kwargs)
        self._execution_slots = asyncio.Semaphore(self.config.max_concurrent)
        self._queue_slots = asyncio.Semaphore(self.config.max_queue)
        self._active_count = 0
        self._queued_count = 0
        self._total_executed = 0
        self._total_rejected = 0
        self._total_timeouts = 0
        self._lock = asyncio.Lock()
    
    async def execute(self, coro) -> Any:
        if not await self._acquire_queue_slot():
            self._total_rejected += 1
            raise BulkheadFullError(f"Bulkhead '{self.name}' queue full")
        
        try:
            if not await self._acquire_execution_slot():
                self._total_timeouts += 1
                raise BulkheadTimeoutError(f"Bulkhead '{self.name}' queue timeout")
            try:
                return await coro
            finally:
                self._execution_slots.release()
                async with self._lock: self._active_count -= 1
        finally:
            self._queue_slots.release()
            async with self._lock: self._queued_count -= 1
    
    async def _acquire_queue_slot(self) -> bool:
        if self._queue_slots.locked(): return False
        await self._queue_slots.acquire()
        async with self._lock: self._queued_count += 1
        return True
    
    async def _acquire_execution_slot(self) -> bool:
        try:
            await asyncio.wait_for(self._execution_slots.acquire(), timeout=self.config.queue_timeout)
            async with self._lock:
                self._active_count += 1
                self._total_executed += 1
            return True
        except asyncio.TimeoutError:
            return False