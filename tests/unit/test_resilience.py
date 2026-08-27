"""
Unit tests for resilience patterns
"""

import pytest
import asyncio
from unittest.mock import AsyncMock, patch

from resilience.circuit_breaker import (
    CircuitBreaker, CircuitBreakerConfig, CircuitBreakerOpenError, CircuitState
)
from resilience.bulkhead import Bulkhead, BulkheadConfig, BulkheadFullError
from resilience.retry import retry_with_backoff, RetryConfig, RetryExhaustedError


class TestCircuitBreaker:
    """Tests for Circuit Breaker pattern"""
    
    @pytest.fixture
    def cb(self):
        return CircuitBreaker("test", failure_threshold=3, recovery_timeout=1.0)
    
    @pytest.mark.asyncio
    async def test_initial_state_is_closed(self, cb):
        assert cb.state == CircuitState.CLOSED
        assert cb.current_state == "closed"
    
    @pytest.mark.asyncio
    async def test_successful_call(self, cb):
        mock_func = AsyncMock(return_value="success")
        result = await cb.call(mock_func, "arg1", kwarg1="value1")
        
        assert result == "success"
        assert cb.failures == 0
        mock_func.assert_called_once_with("arg1", kwarg1="value1")
    
    @pytest.mark.asyncio
    async def test_failure_count_increments(self, cb):
        mock_func = AsyncMock(side_effect=Exception("error"))
        
        with pytest.raises(Exception):
            await cb.call(mock_func)
        
        assert cb.failures == 1
        assert cb.state == CircuitState.CLOSED
    
    @pytest.mark.asyncio
    async def test_circuit_opens_after_threshold(self, cb):
        mock_func = AsyncMock(side_effect=Exception("error"))
        
        # Trigger failures up to threshold
        for _ in range(3):
            with pytest.raises(Exception):
                await cb.call(mock_func)
        
        assert cb.state == CircuitState.OPEN
    
    @pytest.mark.asyncio
    async def test_circuit_open_rejects_calls(self, cb):
        # Force circuit open
        await cb.force_open()
        
        mock_func = AsyncMock(return_value="success")
        
        with pytest.raises(CircuitBreakerOpenError):
            await cb.call(mock_func)
        
        mock_func.assert_not_called()
    
    @pytest.mark.asyncio
    async def test_circuit_recovers_through_half_open(self):
        # success_threshold is stated rather than left to the default, because every
        # assertion below is about how many good calls it takes to close again.
        cb = CircuitBreaker("test", failure_threshold=1, recovery_timeout=0.1,
                            success_threshold=2)

        failing = AsyncMock(side_effect=Exception("error"))
        with pytest.raises(Exception):
            await cb.call(failing)
        assert cb.state == CircuitState.OPEN

        # Inside the recovery window the circuit refuses without calling through.
        blocked = AsyncMock(return_value="success")
        with pytest.raises(CircuitBreakerOpenError):
            await cb.call(blocked)
        blocked.assert_not_called()

        await asyncio.sleep(0.2)

        # Past the window the circuit probes the service: the call is allowed, but
        # one good result is not proof of recovery, so it stays half-open.
        ok = AsyncMock(return_value="success")
        assert await cb.call(ok) == "success"
        assert cb.state == CircuitState.HALF_OPEN

        # Reaching success_threshold is what closes it.
        assert await cb.call(ok) == "success"
        assert cb.state == CircuitState.CLOSED
    
    @pytest.mark.asyncio
    async def test_metrics_tracking(self, cb):
        mock_success = AsyncMock(return_value="success")
        mock_fail = AsyncMock(side_effect=Exception("error"))
        
        await cb.call(mock_success)
        
        with pytest.raises(Exception):
            await cb.call(mock_fail)
        
        metrics = cb.get_metrics()
        assert metrics["total_calls"] == 2
        assert metrics["total_successes"] == 1
        assert metrics["total_failures"] == 1


class TestBulkhead:
    """Tests for Bulkhead pattern"""
    
    @pytest.fixture
    def bulkhead(self):
        return Bulkhead("test", max_concurrent=2, max_queue=2)
    
    @pytest.mark.asyncio
    async def test_successful_execution(self, bulkhead):
        async def coro():
            return "success"
        
        result = await bulkhead.execute(coro())
        assert result == "success"
    
    @pytest.mark.asyncio
    async def test_concurrent_limit_enforced(self, bulkhead):
        running = 0
        max_running = 0
        
        async def coro():
            nonlocal running, max_running
            running += 1
            max_running = max(max_running, running)
            await asyncio.sleep(0.1)
            running -= 1
            return "done"
        
        # Start 4 concurrent operations
        tasks = [bulkhead.execute(coro()) for _ in range(4)]
        await asyncio.gather(*tasks)
        
        # Max concurrent should not exceed limit
        assert max_running <= 2
    
    @pytest.mark.asyncio
    async def test_queue_full_rejection(self, bulkhead):
        async def slow_coro():
            await asyncio.sleep(1)
            return "done"
        
        # Fill up concurrent slots and queue
        tasks = [asyncio.create_task(bulkhead.execute(slow_coro())) for _ in range(4)]
        await asyncio.sleep(0.05)  # Let tasks start
        
        # Next call should be rejected. execute() takes an already-created coroutine,
        # so a rejected one is never awaited and must be closed by whoever made it.
        rejected = slow_coro()
        with pytest.raises(BulkheadFullError):
            await bulkhead.execute(rejected)
        rejected.close()

        # Cleanup
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    
    @pytest.mark.asyncio
    async def test_metrics(self, bulkhead):
        async def coro():
            return "success"
        
        await bulkhead.execute(coro())
        
        metrics = bulkhead.get_metrics()
        assert metrics["name"] == "test"
        assert metrics["max_concurrent"] == 2
        assert metrics["total_executed"] == 1


class TestRetry:
    """Tests for Retry pattern"""
    
    @pytest.mark.asyncio
    async def test_success_on_first_attempt(self):
        mock_func = AsyncMock(return_value="success")
        config = RetryConfig(max_attempts=3)
        
        result = await retry_with_backoff(mock_func, config)
        
        assert result == "success"
        assert mock_func.call_count == 1
    
    @pytest.mark.asyncio
    async def test_retry_on_failure(self):
        # ConnectionError is in RetryConfig.retryable_exceptions; a bare Exception
        # is not, and asking for one here would be asserting a policy the module
        # deliberately does not have.
        mock_func = AsyncMock(side_effect=[ConnectionError("error"), "success"])
        config = RetryConfig(max_attempts=3, base_delay=0.01)
        
        result = await retry_with_backoff(mock_func, config)
        
        assert result == "success"
        assert mock_func.call_count == 2
    
    @pytest.mark.asyncio
    async def test_retry_exhausted(self):
        mock_func = AsyncMock(side_effect=ConnectionError("persistent error"))
        config = RetryConfig(max_attempts=3, base_delay=0.01)
        
        with pytest.raises(RetryExhaustedError) as exc_info:
            await retry_with_backoff(mock_func, config)
        
        assert mock_func.call_count == 3
        assert "All 3 attempts failed" in str(exc_info.value)
    
    @pytest.mark.asyncio
    async def test_no_retry_on_non_retryable_exception(self):
        mock_func = AsyncMock(side_effect=ValueError("not retryable"))
        config = RetryConfig(max_attempts=3)
        
        with pytest.raises(ValueError):
            await retry_with_backoff(mock_func, config)
        
        assert mock_func.call_count == 1
    
    @pytest.mark.asyncio
    async def test_exponential_backoff(self):
        delays = []
        
        async def mock_sleep(delay):
            delays.append(delay)
        
        mock_func = AsyncMock(side_effect=[ConnectionError("error"), ConnectionError("error"), "success"])
        config = RetryConfig(max_attempts=3, base_delay=1.0, jitter=False)
        
        with patch('asyncio.sleep', mock_sleep):
            await retry_with_backoff(mock_func, config)
        
        # First retry: 1.0s, Second retry: 2.0s
        assert delays[0] == 1.0
        assert delays[1] == 2.0
