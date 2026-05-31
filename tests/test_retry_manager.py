"""Test cases for the Retry Manager.

Verifies transient versus permanent failure retry rules, backoff timings, and budget timeouts.
"""

import asyncio
import time
from unittest.mock import AsyncMock
import pytest

from vexgateway.core.provider_adapters.retry_manager import RetryManager
from vexgateway.models import FallbackReason, RouteRequest, RouteResult, TaskType


@pytest.fixture
def base_request():
    """Returns a basic RouteRequest."""
    return RouteRequest(
        request_id="req-test",
        task_type=TaskType.chat,
        preferred_model="gpt-3.5-turbo",
        stream=False,
    )


@pytest.mark.asyncio
async def test_retry_on_transient_failure(base_request):
    """Test that RetryManager retries when receiving retryable failures (e.g. 503, timeout)."""
    # 1. Test timeout failure
    retry_mgr = RetryManager(max_retries=2, initial_interval_ms=1)
    
    attempts = 0
    async def invoke_timeout():
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return RouteResult(
                request_id="req-test",
                provider_id="test",
                success=False,
                fallback_reason=FallbackReason.timeout,
            )
        return RouteResult(
            request_id="req-test",
            provider_id="test",
            success=True,
            raw_response_meta={"result": "ok"},
        )

    res = await retry_mgr.invoke_with_retry(invoke_timeout, base_request)
    assert res.success is True
    assert attempts == 3  # Attempt 1 (fail), Attempt 2 (fail), Attempt 3 (success)

    # 2. Test transient HTTP status codes (503)
    attempts = 0
    async def invoke_503():
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return RouteResult(
                request_id="req-test",
                provider_id="test",
                success=False,
                fallback_reason=FallbackReason.provider_error,
                raw_response_meta={"status_code": 503},
            )
        return RouteResult(
            request_id="req-test",
            provider_id="test",
            success=True,
            raw_response_meta={"result": "ok"},
        )

    res = await retry_mgr.invoke_with_retry(invoke_503, base_request)
    assert res.success is True
    assert attempts == 3


@pytest.mark.asyncio
async def test_no_retry_on_permanent_failure(base_request):
    """Test that RetryManager returns immediately on permanent client errors (e.g. 400)."""
    retry_mgr = RetryManager(max_retries=2, initial_interval_ms=1)

    attempts = 0
    async def invoke_400():
        nonlocal attempts
        attempts += 1
        return RouteResult(
            request_id="req-test",
            provider_id="test",
            success=False,
            fallback_reason=FallbackReason.provider_error,
            raw_response_meta={"status_code": 400},
        )

    res = await retry_mgr.invoke_with_retry(invoke_400, base_request)
    assert res.success is False
    assert attempts == 1  # Fails once and exits without retrying


@pytest.mark.asyncio
async def test_max_retries_exhausted(base_request):
    """Test that RetryManager gives up after executing max_retries attempts."""
    # max_retries = 2 means 3 attempts total
    retry_mgr = RetryManager(max_retries=2, initial_interval_ms=1)

    attempts = 0
    async def invoke_always_fail():
        nonlocal attempts
        attempts += 1
        return RouteResult(
            request_id="req-test",
            provider_id="test",
            success=False,
            fallback_reason=FallbackReason.none,
            raw_response_meta={"status_code": 503},
        )

    res = await retry_mgr.invoke_with_retry(invoke_always_fail, base_request)
    assert res.success is False
    assert res.fallback_reason == FallbackReason.provider_error
    assert attempts == 3


@pytest.mark.asyncio
async def test_deadline_respected(base_request):
    """Test that RetryManager stops retrying once the timeout budget is exhausted."""
    # Set timeout to 0.05 seconds, initial interval to 100ms
    retry_mgr = RetryManager(max_retries=3, initial_interval_ms=100)

    attempts = 0
    async def invoke_slow():
        nonlocal attempts
        attempts += 1
        # Sleep to consume budget
        await asyncio.sleep(0.02)
        return RouteResult(
            request_id="req-test",
            provider_id="test",
            success=False,
            fallback_reason=FallbackReason.timeout,
        )

    # Invoke with a very tight deadline (e.g. 0.03 seconds)
    start_time = time.perf_counter()
    res = await retry_mgr.invoke_with_retry(invoke_slow, base_request, timeout_seconds=0.03)
    duration = time.perf_counter() - start_time

    assert res.success is False
    # Should stop after attempt 1 because 0.02s + 100ms backoff exceeds 0.03s budget!
    assert attempts == 1
    assert duration < 0.1
