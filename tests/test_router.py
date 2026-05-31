"""Test cases for the Request Router.

Verifies priority resolution, capability routing, model mapping aliases, and degraded endpoint avoidance.
"""

import asyncio
import os
import tempfile
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import pytest_asyncio

from vexgateway.core.health_monitor import HealthMonitor
from vexgateway.core.provider_registry import ProviderRegistry
from vexgateway.core.router import Router
from vexgateway.db import init_db
from vexgateway.models import (
    AuthStrategy,
    CreateProviderRequest,
    ProviderHealthStatus,
    ProviderType,
    RouteRequest,
    TaskType,
)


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
async def test_router_priority_and_capabilities(temp_db_path):
    """Test resolving and prioritizing providers based on priority and capabilities."""
    registry = ProviderRegistry(temp_db_path)
    health = HealthMonitor(temp_db_path)

    # Register Provider A: priority 50, capability: chat
    await registry.create_provider(
        CreateProviderRequest(
            provider_id="provider-a",
            provider_type=ProviderType.openai_compatible,
            base_url="http://localhost:8001",
            auth_strategy=AuthStrategy.none,
            priority=50,
            capabilities=["chat"],
            model_map={"smart-model": "gpt-4"},
        )
    )

    # Register Provider B: priority 10, capability: chat (higher priority because lower value)
    await registry.create_provider(
        CreateProviderRequest(
            provider_id="provider-b",
            provider_type=ProviderType.openai_compatible,
            base_url="http://localhost:8002",
            auth_strategy=AuthStrategy.none,
            priority=10,
            capabilities=["chat"],
            model_map={"smart-model": "gpt-4"},
        )
    )

    # Register Provider C: priority 5, capability: code
    await registry.create_provider(
        CreateProviderRequest(
            provider_id="provider-c",
            provider_type=ProviderType.openai_compatible,
            base_url="http://localhost:8003",
            auth_strategy=AuthStrategy.none,
            priority=5,
            capabilities=["code"],
        )
    )

    async with httpx.AsyncClient() as client:
        router = Router(registry, health, client)

        # Resolve for chat: should yield provider-b then provider-a (by priority)
        chat_req = RouteRequest(
            request_id="req-1",
            task_type=TaskType.chat,
            preferred_model="smart-model",
        )
        candidates = await router.resolve_candidates(chat_req)
        prioritized = await router.prioritize_candidates(candidates)
        assert [p.provider_id for p in prioritized] == ["provider-b", "provider-a"]

        # Resolve for code: should yield provider-c only
        code_req = RouteRequest(
            request_id="req-2",
            task_type=TaskType.code,
        )
        candidates = await router.resolve_candidates(code_req)
        prioritized = await router.prioritize_candidates(candidates)
        assert [p.provider_id for p in prioritized] == ["provider-c"]


@pytest.mark.asyncio
async def test_router_degraded_and_unavailable_avoidance(temp_db_path):
    """Test that the router places degraded providers at the bottom and avoids unavailable ones."""
    registry = ProviderRegistry(temp_db_path)
    health = HealthMonitor(temp_db_path)

    # Register Provider A: priority 10, capability: chat
    await registry.create_provider(
        CreateProviderRequest(
            provider_id="provider-a",
            provider_type=ProviderType.openai_compatible,
            base_url="http://localhost:8001",
            auth_strategy=AuthStrategy.none,
            priority=10,
            capabilities=["chat"],
        )
    )

    # Register Provider B: priority 50, capability: chat
    await registry.create_provider(
        CreateProviderRequest(
            provider_id="provider-b",
            provider_type=ProviderType.openai_compatible,
            base_url="http://localhost:8002",
            auth_strategy=AuthStrategy.none,
            priority=50,
            capabilities=["chat"],
        )
    )

    # Set Provider A as degraded (e.g. 3 consecutive failures)
    await health.record_attempt("provider-a", False, 100)
    await health.record_attempt("provider-a", False, 100)
    await health.record_attempt("provider-a", False, 100)
    status_a = await health.get_provider_status("provider-a")
    assert status_a == ProviderHealthStatus.degraded

    async with httpx.AsyncClient() as client:
        router = Router(registry, health, client)

        # Degraded provider-a (priority 10) should be placed at the bottom, so provider-b (priority 50, healthy) comes first
        chat_req = RouteRequest(
            request_id="req-1",
            task_type=TaskType.chat,
        )
        candidates = await router.resolve_candidates(chat_req)
        prioritized = await router.prioritize_candidates(candidates)
        assert [p.provider_id for p in prioritized] == ["provider-b", "provider-a"]

        # Set Provider A as unavailable (5 consecutive failures)
        await health.record_attempt("provider-a", False, 100)
        await health.record_attempt("provider-a", False, 100)
        status_a = await health.get_provider_status("provider-a")
        assert status_a == ProviderHealthStatus.unavailable

        # Provider A should be completely avoided/filtered out
        prioritized = await router.prioritize_candidates(candidates)
        assert [p.provider_id for p in prioritized] == ["provider-b"]
