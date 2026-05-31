"""Test cases for the Usage Meter.

Verifies non-blocking async token registration, request/response timing, and SQLite writes.
"""

import asyncio
import os
import tempfile

import pytest
import pytest_asyncio

from vexgateway.core.usage_meter import UsageMeter
from vexgateway.db import get_usage_summary, init_db, list_usage_metrics
from vexgateway.models import RouteRequest, RouteResult, TaskType


@pytest_asyncio.fixture
async def temp_db_path():
    """Fixture providing a clean initialized SQLite file path for each test."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    await init_db(path)
    yield path
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


@pytest.mark.asyncio
async def test_record_usage_and_summary(temp_db_path):
    """Test registering usage metric logs and querying statistics summary."""
    meter = UsageMeter(temp_db_path)

    request = RouteRequest(
        request_id="req-test-1",
        session_id="session-xyz",
        task_type=TaskType.chat,
        preferred_model="gpt-4o",
        stream=False,
    )

    result = RouteResult(
        request_id="req-test-1",
        provider_id="openai-provider",
        upstream_model="gpt-4o-2024-05-13",
        normalized_model="gpt-4o",
        success=True,
        fallback_used=False,
        latency_ms=150,
        token_usage={
            "prompt_tokens": 1000,
            "completion_tokens": 500,
            "total_tokens": 1500,
        },
    )

    await meter.record_usage(request, result)

    # Verify summary
    summary = await get_usage_summary(temp_db_path)
    assert summary["total_requests"] == 1
    assert summary["total_prompt_tokens"] == 1000
    assert summary["total_completion_tokens"] == 500
    assert summary["total_tokens"] == 1500
    assert summary["fallback_count"] == 0
    # gpt-4o cost: 1000 * 5.0/1M + 500 * 15.0/1M = 0.005 + 0.0075 = 0.0125
    assert summary["total_estimated_cost"] == 0.0125

    # Verify record listing
    records = await list_usage_metrics(temp_db_path)
    assert len(records) == 1
    assert records[0]["request_id"] == "req-test-1"
    assert records[0]["session_id"] == "session-xyz"
    assert records[0]["estimated_cost"] == 0.0125
