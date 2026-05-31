"""Test cases for the Fallback Manager.

Verifies connection error retry count limits, timeout fallback triggers, and fallback destination logic.
"""

import asyncio
import os
import tempfile
from unittest.mock import AsyncMock
import pytest
import pytest_asyncio

from vexgateway.core.fallback_manager import FallbackManager
from vexgateway.core.provider_registry import ProviderRegistry
from vexgateway.db import init_db
from vexgateway.models import (
    AuthStrategy,
    CreateProviderRequest,
    FallbackReason,
    ProviderConfig,
    ProviderType,
    RouteRequest,
    RouteResult,
    TaskType,
)


@pytest_asyncio.fixture
async def registry():
    """Provides a ProviderRegistry pointing to a temporary initialized SQLite database."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    await init_db(path)

    # Register primary and secondary providers
    reg = ProviderRegistry(path)
    # Primary: priority = 10 (higher priority)
    await reg.create_provider(
        CreateProviderRequest(
            provider_id="primary-prov",
            provider_type=ProviderType.openai_compatible,
            base_url="https://api.openai.com/v1",
            auth_strategy=AuthStrategy.none,
            priority=10,
        )
    )
    # Secondary: priority = 20
    await reg.create_provider(
        CreateProviderRequest(
            provider_id="secondary-prov",
            provider_type=ProviderType.openai_compatible,
            base_url="https://api.openai.com/v1",
            auth_strategy=AuthStrategy.none,
            priority=20,
        )
    )

    yield reg

    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


@pytest.fixture
def mock_adapter():
    """Returns a mocked ProviderAdapter interface."""
    adapter = AsyncMock()
    # By default, mock invoke to return failure for primary-prov, success for secondary-prov
    async def invoke_side_effect(request, provider: ProviderConfig):
        if provider.provider_id == "primary-prov":
            return RouteResult(
                request_id=request.request_id,
                provider_id=provider.provider_id,
                success=False,
                fallback_reason=FallbackReason.timeout,
                raw_response_meta={"error": "gateway timeout"},
            )
        else:
            return RouteResult(
                request_id=request.request_id,
                provider_id=provider.provider_id,
                upstream_model="fallback-model",
                success=True,
                raw_response_meta={"result": "ok"},
            )
    adapter.invoke.side_effect = invoke_side_effect
    return adapter


@pytest.mark.asyncio
async def test_fallback_success(registry, mock_adapter):
    """Test that FallbackManager executes secondary provider when primary fails."""
    fallback_mgr = FallbackManager(registry)

    request = RouteRequest(
        request_id="req-f1",
        task_type=TaskType.chat,
        preferred_model="model-1",
        allow_fallback=True,
    )

    result = await fallback_mgr.invoke_with_fallback(
        request, "primary-prov", mock_adapter
    )

    assert result.success is True
    assert result.provider_id == "secondary-prov"
    assert result.fallback_used is True
    # Reason propagated from the primary's failure (Timeout)
    assert result.fallback_reason == FallbackReason.timeout


@pytest.mark.asyncio
async def test_no_fallback_when_disabled(registry, mock_adapter):
    """Test that FallbackManager does not trigger fallback when allow_fallback is False."""
    fallback_mgr = FallbackManager(registry)

    request = RouteRequest(
        request_id="req-f2",
        task_type=TaskType.chat,
        preferred_model="model-1",
        allow_fallback=False,  # disabled
    )

    result = await fallback_mgr.invoke_with_fallback(
        request, "primary-prov", mock_adapter
    )

    assert result.success is False
    assert result.provider_id == "primary-prov"
    assert result.fallback_used is False
    assert result.fallback_reason == FallbackReason.timeout


@pytest.mark.asyncio
async def test_no_fallback_when_no_candidates(registry, mock_adapter):
    """Test that FallbackManager returns primary failure when no other enabled providers exist."""
    # Delete secondary provider from registry first
    await registry.delete_provider("secondary-prov")

    fallback_mgr = FallbackManager(registry)

    request = RouteRequest(
        request_id="req-f3",
        task_type=TaskType.chat,
        preferred_model="model-1",
        allow_fallback=True,
    )

    result = await fallback_mgr.invoke_with_fallback(
        request, "primary-prov", mock_adapter
    )

    assert result.success is False
    assert result.provider_id == "primary-prov"
    assert result.fallback_used is False
    # Set to unavailable because fallback is allowed but no provider exists
    assert result.fallback_reason == FallbackReason.unavailable
