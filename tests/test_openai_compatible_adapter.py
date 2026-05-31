"""Test cases for the OpenAI Compatible Adapter.

Verifies request and response mappings, auth handling, error statuses, and SSE stream chunk parses.
"""

import json
from unittest.mock import AsyncMock, MagicMock
import httpx
import pytest

from vexgateway.core.provider_adapters.openai_compatible import (
    OpenAICompatibleAdapter,
)
from vexgateway.models import (
    AuthStrategy,
    ProviderConfig,
    ProviderType,
    RouteRequest,
    TaskType,
)


@pytest.fixture
def mock_client():
    """Returns a mocked HTTP client."""
    return AsyncMock(spec=httpx.AsyncClient)


def test_prepare_request(mock_client):
    """Test converting RouteRequest to OpenAI payload and headers."""
    adapter = OpenAICompatibleAdapter(mock_client)

    provider = ProviderConfig(
        provider_id="test-provider",
        provider_type=ProviderType.openai_compatible,
        base_url="https://api.openai.com/v1",
        auth_strategy=AuthStrategy.bearer,
        api_key_ref="test-secret-key",
        enabled=True,
        priority=100,
        model_map={"smart-model": "gpt-4o"},
        capabilities=["chat"],
        timeout_seconds=15,
        max_retries=1,
        created_at="2026-05-30T20:00:00",
        updated_at="2026-05-30T20:00:00",
    )

    request = RouteRequest(
        request_id="req-123",
        task_type=TaskType.chat,
        preferred_model="smart-model",
        stream=False,
        payload={
            "messages": [{"role": "user", "content": "Hi"}],
            "max_tokens": 100,
            "temperature": 0.7,
        },
    )

    url, headers, body = adapter._prepare_request(request, provider)

    assert url == "https://api.openai.com/v1/chat/completions"
    assert headers["Authorization"] == "Bearer test-secret-key"
    assert headers["Content-Type"] == "application/json"
    assert body["model"] == "gpt-4o"
    assert body["messages"] == [{"role": "user", "content": "Hi"}]
    assert body["max_tokens"] == 100
    assert body["temperature"] == 0.7
    assert body["stream"] is False


@pytest.mark.asyncio
async def test_invoke_success(mock_client):
    """Test successful invoke (non-streaming) returns success RouteResult."""
    adapter = OpenAICompatibleAdapter(mock_client)

    provider = ProviderConfig(
        provider_id="test-provider",
        provider_type=ProviderType.openai_compatible,
        base_url="https://api.openai.com/v1",
        auth_strategy=AuthStrategy.none,
        enabled=True,
        priority=100,
        model_map={},
        capabilities=["chat"],
        timeout_seconds=15,
        max_retries=1,
        created_at="2026-05-30T20:00:00",
        updated_at="2026-05-30T20:00:00",
    )

    request = RouteRequest(
        request_id="req-123",
        task_type=TaskType.chat,
        preferred_model="gpt-3.5-turbo",
        stream=False,
        payload={"messages": [{"role": "user", "content": "Hi"}]},
    )

    # Configure mock response
    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "id": "chatcmpl-123",
        "object": "chat.completion",
        "created": 1677625196,
        "model": "gpt-3.5-turbo-0301",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Hello there!"},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 10,
            "completion_tokens": 15,
            "total_tokens": 25,
        },
    }
    mock_client.post.return_value = mock_response

    result = await adapter.invoke(request, provider)

    assert result.success is True
    assert result.provider_id == "test-provider"
    assert result.upstream_model == "gpt-3.5-turbo-0301"
    assert result.raw_response_meta["finish_reason"] == "stop"
    assert result.token_usage["prompt_tokens"] == 10
    assert result.token_usage["completion_tokens"] == 15
    assert result.token_usage["total_tokens"] == 25


@pytest.mark.asyncio
async def test_invoke_error(mock_client):
    """Test non-200 status code translates to a failed RouteResult."""
    adapter = OpenAICompatibleAdapter(mock_client)

    provider = ProviderConfig(
        provider_id="test-provider",
        provider_type=ProviderType.openai_compatible,
        base_url="https://api.openai.com/v1",
        auth_strategy=AuthStrategy.none,
        enabled=True,
        priority=100,
        model_map={},
        capabilities=["chat"],
        timeout_seconds=15,
        max_retries=1,
        created_at="2026-05-30T20:00:00",
        updated_at="2026-05-30T20:00:00",
    )

    request = RouteRequest(
        request_id="req-123",
        task_type=TaskType.chat,
        preferred_model="gpt-3.5-turbo",
        stream=False,
        payload={"messages": [{"role": "user", "content": "Hi"}]},
    )

    # Configure mock error response
    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 401
    mock_response.text = '{"error": "Unauthorized"}'
    mock_client.post.return_value = mock_response

    result = await adapter.invoke(request, provider)

    assert result.success is False
    assert result.provider_id == "test-provider"
    assert result.raw_response_meta["status_code"] == 401


@pytest.mark.asyncio
async def test_invoke_stream(mock_client):
    """Test invoke_stream parses SSE lines correctly."""
    adapter = OpenAICompatibleAdapter(mock_client)

    provider = ProviderConfig(
        provider_id="test-provider",
        provider_type=ProviderType.openai_compatible,
        base_url="https://api.openai.com/v1",
        auth_strategy=AuthStrategy.none,
        enabled=True,
        priority=100,
        model_map={},
        capabilities=["chat"],
        timeout_seconds=15,
        max_retries=1,
        created_at="2026-05-30T20:00:00",
        updated_at="2026-05-30T20:00:00",
    )

    request = RouteRequest(
        request_id="req-123",
        task_type=TaskType.chat,
        preferred_model="gpt-3.5-turbo",
        stream=True,
        payload={"messages": [{"role": "user", "content": "Hi"}]},
    )

    # Build lines yielding SSE data chunks
    sse_chunks = [
        'data: {"choices": [{"delta": {"content": "Hello"}, "finish_reason": null}]}',
        "",
        'data: {"choices": [{"delta": {"content": " world"}, "finish_reason": null}]}',
        "",
        'data: {"choices": [{"delta": {}, "finish_reason": "stop"}]}',
        "",
        "data: [DONE]",
    ]

    class MockResponse:
        """Mock stream response yielding lines."""

        status_code = 200

        async def aiter_lines(self):
            for chunk in sse_chunks:
                yield chunk

        async def aclose(self):
            pass

    mock_client.build_request.return_value = MagicMock(spec=httpx.Request)
    mock_client.send.return_value = MockResponse()

    chunks = []
    async for chunk in adapter.invoke_stream(request, provider):
        chunks.append(chunk)

    assert len(chunks) == 3
    assert chunks[0]["content"] == "Hello"
    assert chunks[1]["content"] == " world"
    assert chunks[2]["finish_reason"] == "stop"
