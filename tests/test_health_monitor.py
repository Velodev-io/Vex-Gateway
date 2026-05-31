"""Test cases for the Health Monitor.

Verifies background checks, error rate triggers, latency logs, and degraded status states.
"""

import os
import tempfile
import pytest
import pytest_asyncio

from vexgateway.core.health_monitor import HealthMonitor
from vexgateway.core.provider_registry import ProviderRegistry
from vexgateway.db import init_db
from vexgateway.models import (
    AuthStrategy,
    CreateProviderRequest,
    ProviderHealthStatus,
    ProviderType,
)


@pytest_asyncio.fixture
async def temp_db_and_monitor():
    """Provides a HealthMonitor and initialized SQLite database with a registered provider."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    await init_db(path)

    # Register provider to satisfy foreign keys
    registry = ProviderRegistry(path)
    await registry.create_provider(
        CreateProviderRequest(
            provider_id="health-test",
            provider_type=ProviderType.openai_compatible,
            base_url="https://api.openai.com/v1",
            auth_strategy=AuthStrategy.none,
        )
    )

    monitor = HealthMonitor(path)
    yield path, monitor

    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


@pytest.mark.asyncio
async def test_health_recording_and_consecutive_failure_reset(temp_db_and_monitor):
    """Test recording attempts updates statistics and resetting consecutive failures on success."""
    _, monitor = temp_db_and_monitor

    # 1. Record 2 failures
    await monitor.record_attempt("health-test", success=False, latency_ms=150.0)
    await monitor.record_attempt("health-test", success=False, latency_ms=250.0)

    status = await monitor.get_provider_status("health-test")
    assert status == ProviderHealthStatus.degraded

    # 2. Record a success
    await monitor.record_attempt("health-test", success=True, latency_ms=100.0)
    # Consecutive failures should reset to 0
    # Let's check error rate: 2 failures + 1 success = 2/3 = 66% (still degraded)
    status = await monitor.get_provider_status("health-test")
    assert status == ProviderHealthStatus.degraded

    # Let's record 19 more successes to wash out the failures (making 1 failure out of 20 = 5% error rate)
    for _ in range(19):
        await monitor.record_attempt("health-test", success=True, latency_ms=50.0)

    # Now the window contains 20 attempts with only 1 failure (since the first failure is pushed out)
    # Actually wait: 2 failures + 20 successes = 22 attempts total, last 20 has 0 failures!
    # So error rate should be 0.0, consecutive_failures = 0
    status = await monitor.get_provider_status("health-test")
    assert status == ProviderHealthStatus.healthy
    assert await monitor.is_provider_available("health-test") is True


@pytest.mark.asyncio
async def test_health_status_transitions(temp_db_and_monitor):
    """Test transitions healthy -> degraded -> unavailable based on consecutive failures."""
    _, monitor = temp_db_and_monitor

    # Initial state (unrecorded defaults to healthy)
    assert await monitor.get_provider_status("health-test") == ProviderHealthStatus.healthy

    # 1 failure -> degraded (due to error_rate = 1.0)
    await monitor.record_attempt("health-test", success=False, latency_ms=100.0)
    assert await monitor.get_provider_status("health-test") == ProviderHealthStatus.degraded

    # 3 consecutive failures -> degraded (due to consecutive_failures = 3)
    await monitor.record_attempt("health-test", success=False, latency_ms=100.0)
    await monitor.record_attempt("health-test", success=False, latency_ms=100.0)
    assert await monitor.get_provider_status("health-test") == ProviderHealthStatus.degraded

    # 5 consecutive failures -> unavailable
    await monitor.record_attempt("health-test", success=False, latency_ms=100.0)
    await monitor.record_attempt("health-test", success=False, latency_ms=100.0)
    
    assert await monitor.get_provider_status("health-test") == ProviderHealthStatus.unavailable
    # Provider is now unavailable to route calls
    assert await monitor.is_provider_available("health-test") is False
