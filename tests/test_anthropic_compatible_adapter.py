"""Test cases for the Anthropic Compatible Adapter.

Verifies request payload structures, system message extractions, response maps, and SSE stream chunks.
"""

import json
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from vexgateway.core.provider_adapters.anthropic_compatible import (
    AnthropicCompatibleAdapter,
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


def test_prepare_request_anthropic(mock_client):
    """Test converting RouteRequest to Anthropic payload and headers, verifying system extraction."""
    adapter = AnthropicCompatibleAdapter(mock_client)

    provider = ProviderConfig(
        provider_id="anthropic-provider",
        provider_type=ProviderType.anthropic_compatible,
        base_url="https://api.anthropic.com",
        auth_strategy=AuthStrategy.api_key_header,
        api_key_ref="sk-ant-testkey",
        enabled=True,
        priority=100,
        model_map={"smart-model": "claude-3-5-sonnet-20241022"},
        capabilities=["chat"],
        timeout_seconds=20,
        max_retries=1,
        created_at="2026-05-30T20:00:00",
        updated_at="2026-05-30T20:00:00",
    )

    request = RouteRequest(
        request_id="req-ant-123",
        task_type=TaskType.chat,
        preferred_model="smart-model",
        stream=False,
        payload={
            "messages": [
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": "Hello"},
            ],
            "max_tokens": 512,
            "temperature": 0.5,
        },
    )

    url, headers, body = adapter._prepare_request(request, provider)

    assert url == "https://api.anthropic.com/v1/messages"
    assert headers["x-api-key"] == "sk-ant-testkey"
    assert headers["anthropic-version"] == "2023-06-01"
    assert headers["Content-Type"] == "application/json"
    assert body["model"] == "claude-3-5-sonnet-20241022"
    assert body["system"] == "You are a helpful assistant."
    assert body["messages"] == [{"role": "user", "content": "Hello"}]
    assert body["max_tokens"] == 512
    assert body["temperature"] == 0.5
    assert body["stream"] is False


@pytest.mark.asyncio
async def test_invoke_success_anthropic(mock_client):
    """Test successful Anthropic invoke returns success RouteResult."""
    adapter = AnthropicCompatibleAdapter(mock_client)

    provider = ProviderConfig(
        provider_id="anthropic-provider",
        provider_type=ProviderType.anthropic_compatible,
        base_url="https://api.anthropic.com",
        auth_strategy=AuthStrategy.bearer,
        api_key_ref="sk-ant-testkey",
        enabled=True,
        priority=100,
        model_map={},
        capabilities=["chat"],
        timeout_seconds=20,
        max_retries=1,
        created_at="2026-05-30T20:00:00",
        updated_at="2026-05-30T20:00:00",
    )

    request = RouteRequest(
        request_id="req-ant-123",
        task_type=TaskType.chat,
        preferred_model="claude-3-5-sonnet-20241022",
        stream=False,
        payload={"messages": [{"role": "user", "content": "Hello"}]},
    )

    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "id": "msg-123",
        "type": "message",
        "role": "assistant",
        "content": [{"type": "text", "text": "Hello user!"}],
        "model": "claude-3-5-sonnet-20241022",
        "stop_reason": "end_turn",
        "usage": {
            "input_tokens": 15,
            "output_tokens": 20,
        },
    }
    mock_client.post.return_value = mock_response

    result = await adapter.invoke(request, provider)

    assert result.success is True
    assert result.provider_id == "anthropic-provider"
    assert result.upstream_model == "claude-3-5-sonnet-20241022"
    assert result.token_usage["prompt_tokens"] == 15
    assert result.token_usage["completion_tokens"] == 20
    assert result.token_usage["total_tokens"] == 35
    assert result.raw_response_meta["content"] == "Hello user!"


@pytest.mark.asyncio
async def test_invoke_stream_anthropic(mock_client):
    """Test Anthropic invoke_stream parses SSE content and message deltas."""
    adapter = AnthropicCompatibleAdapter(mock_client)

    provider = ProviderConfig(
        provider_id="anthropic-provider",
        provider_type=ProviderType.anthropic_compatible,
        base_url="https://api.anthropic.com",
        auth_strategy=AuthStrategy.none,
        enabled=True,
        priority=100,
        model_map={},
        capabilities=["chat"],
        timeout_seconds=20,
        max_retries=1,
        created_at="2026-05-30T20:00:00",
        updated_at="2026-05-30T20:00:00",
    )

    request = RouteRequest(
        request_id="req-ant-123",
        task_type=TaskType.chat,
        preferred_model="claude-3-5-sonnet-20241022",
        stream=True,
        payload={"messages": [{"role": "user", "content": "Hello"}]},
    )

    sse_chunks = [
        'data: {"type": "message_start", "message": {"id": "msg-123", "type": "message"}}',
        "",
        'data: {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}',
        "",
        'data: {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hello"}}',
        "",
        'data: {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": " world!"}}',
        "",
        'data: {"type": "content_block_stop", "index": 0}',
        "",
        'data: {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": null}}',
        "",
        'data: {"type": "message_stop"}',
    ]

    class MockResponse:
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
    assert chunks[0] == {"content": "Hello", "finish_reason": None}
    assert chunks[1] == {"content": " world!", "finish_reason": None}
    assert chunks[2] == {"content": "", "finish_reason": "end_turn"}
