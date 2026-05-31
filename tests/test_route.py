"""Test cases for the completions route endpoint.

Verifies route successes, disabled/missing providers, and stream formats.
"""

import asyncio
import os
import tempfile
from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient

from vexgateway.config import get_settings
from vexgateway.core.provider_registry import ProviderRegistry
from vexgateway.db import init_db
from vexgateway.main import app
from vexgateway.models import AuthStrategy, CreateProviderRequest, ProviderType, RouteResult


@pytest.fixture
def test_client():
    """Provides a TestClient with a fresh temporary database path configured."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)

    os.environ["VEXGATEWAY_DB_PATH"] = path
    get_settings.cache_clear()

    asyncio.run(init_db(path))

    # Register a standard provider for routing tests
    registry = ProviderRegistry(path)
    asyncio.run(
        registry.create_provider(
            CreateProviderRequest(
                provider_id="openai-provider",
                provider_type=ProviderType.openai_compatible,
                base_url="https://api.openai.com/v1",
                auth_strategy=AuthStrategy.bearer,
                api_key_ref="sk-test",
            )
        )
    )
    asyncio.run(
        registry.create_provider(
            CreateProviderRequest(
                provider_id="disabled-provider",
                provider_type=ProviderType.openai_compatible,
                base_url="https://api.openai.com/v1",
                auth_strategy=AuthStrategy.none,
                enabled=False,
            )
        )
    )

    with TestClient(app) as client:
        yield client

    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass
    del os.environ["VEXGATEWAY_DB_PATH"]
    get_settings.cache_clear()


def test_route_success(test_client):
    """Test routing successfully to an active provider returns RouteResult."""
    payload = {
        "request_id": "req-1",
        "task_type": "chat",
        "preferred_model": "smart-model",
        "stream": False,
        "metadata": {"provider_id": "openai-provider"},
        "payload": {"messages": [{"role": "user", "content": "Hello"}]},
    }

    mock_result = RouteResult(
        request_id="req-1",
        provider_id="openai-provider",
        upstream_model="gpt-4o",
        normalized_model="smart-model",
        success=True,
        fallback_used=False,
        latency_ms=120,
        token_usage={
            "prompt_tokens": 10,
            "completion_tokens": 12,
            "total_tokens": 22,
        },
        raw_response_meta={},
    )

    # Patch the adapter's invoke method to return our mock result
    with patch(
        "vexgateway.core.provider_adapters.openai_compatible.OpenAICompatibleAdapter.invoke",
        new_callable=AsyncMock,
    ) as mock_invoke:
        mock_invoke.return_value = mock_result

        response = test_client.post("/route", json=payload)
        assert response.status_code == 200
        json_data = response.json()
        assert json_data["success"] is True
        assert json_data["provider_id"] == "openai-provider"
        assert json_data["latency_ms"] == 120
        assert json_data["token_usage"]["total_tokens"] == 22


def test_route_missing_provider(test_client):
    """Test routing to a missing provider returns 404."""
    payload = {
        "request_id": "req-2",
        "task_type": "chat",
        "preferred_model": "smart-model",
        "stream": False,
        "metadata": {"provider_id": "missing-provider"},
        "payload": {"messages": [{"role": "user", "content": "Hello"}]},
    }

    response = test_client.post("/route", json=payload)
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_route_disabled_provider(test_client):
    """Test routing to a disabled provider returns 400."""
    payload = {
        "request_id": "req-3",
        "task_type": "chat",
        "preferred_model": "smart-model",
        "stream": False,
        "metadata": {"provider_id": "disabled-provider"},
        "payload": {"messages": [{"role": "user", "content": "Hello"}]},
    }

    response = test_client.post("/route", json=payload)
    assert response.status_code == 400
    assert "not enabled" in response.json()["detail"].lower()


def test_route_missing_provider_id_param(test_client):
    """Test routing request with no provider_id returns 404 when no candidate matches."""
    payload = {
        "request_id": "req-4",
        "task_type": "chat",
        "preferred_model": "smart-model",
        "stream": False,
        "payload": {"messages": [{"role": "user", "content": "Hello"}]},
    }

    response = test_client.post("/route", json=payload)
    assert response.status_code == 404
    assert "no active or healthy providers" in response.json()["detail"].lower()


def test_route_auto_routing_success(test_client):
    """Test routing request with no provider_id successfully auto-routes when matching provider exists."""
    # The default openai-provider registered in fixture lacks capabilities and model_map.
    # Let's register a new provider that matches the query.
    registry = ProviderRegistry(os.environ["VEXGATEWAY_DB_PATH"])
    asyncio.run(
        registry.create_provider(
            CreateProviderRequest(
                provider_id="auto-chat-provider",
                provider_type=ProviderType.openai_compatible,
                base_url="https://api.openai.com/v1",
                auth_strategy=AuthStrategy.none,
                capabilities=["chat"],
                model_map={"smart-model": "gpt-4o"},
            )
        )
    )

    payload = {
        "request_id": "req-auto",
        "task_type": "chat",
        "preferred_model": "smart-model",
        "stream": False,
        "payload": {"messages": [{"role": "user", "content": "Hello"}]},
    }

    mock_result = RouteResult(
        request_id="req-auto",
        provider_id="auto-chat-provider",
        upstream_model="gpt-4o",
        normalized_model="smart-model",
        success=True,
        fallback_used=False,
        latency_ms=100,
        token_usage={
            "prompt_tokens": 10,
            "completion_tokens": 12,
            "total_tokens": 22,
        },
        raw_response_meta={},
    )

    with patch(
        "vexgateway.core.provider_adapters.openai_compatible.OpenAICompatibleAdapter.invoke",
        new_callable=AsyncMock,
    ) as mock_invoke:
        mock_invoke.return_value = mock_result

        response = test_client.post("/route", json=payload)
        assert response.status_code == 200
        json_data = response.json()
        assert json_data["success"] is True
        assert json_data["provider_id"] == "auto-chat-provider"



def test_route_streaming(test_client):
    """Test that stream=True returns a StreamingResponse with text/event-stream media type."""
    payload = {
        "request_id": "req-stream",
        "task_type": "chat",
        "preferred_model": "smart-model",
        "stream": True,
        "metadata": {"provider_id": "openai-provider"},
        "payload": {"messages": [{"role": "user", "content": "Hello"}]},
    }

    async def mock_generator(*args, **kwargs):
        yield {"content": "Hello", "finish_reason": None}
        yield {"content": " world", "finish_reason": "stop"}

    with patch(
        "vexgateway.core.provider_adapters.openai_compatible.OpenAICompatibleAdapter.invoke_stream",
        new=mock_generator,
    ):
        response = test_client.post("/route", json=payload)
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["Content-Type"]

        lines = [line.decode("utf-8") if isinstance(line, bytes) else line for line in response.iter_lines()]
        # Filter empty lines
        non_empty = [line for line in lines if line]
        assert len(non_empty) == 2
        assert 'data: {"content": "Hello", "finish_reason": null}' in non_empty[0]
        assert 'data: {"content": " world", "finish_reason": "stop"}' in non_empty[1]
