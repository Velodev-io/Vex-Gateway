"""Anthropic-Compatible Adapter.

Implements Anthropic messages format, custom headers, and response mappings.
"""

import json
import time
from typing import Any, AsyncIterator

import httpx

from vexgateway.core.adapter_base import ProviderAdapter
from vexgateway.models import (
    AuthStrategy,
    FallbackReason,
    ProviderConfig,
    RouteRequest,
    RouteResult,
)


class AnthropicCompatibleAdapter(ProviderAdapter):
    """Adapter translating VexGateway schema to Anthropic Messages requests."""

    def __init__(self, http_client: httpx.AsyncClient):
        self.client = http_client

    def _prepare_request(
        self, request: RouteRequest, provider: ProviderConfig
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        """Resolve request endpoint URL, headers, and body payload for Anthropic."""
        url = f"{provider.base_url.rstrip('/')}/v1/messages"

        # Configure Authentication Headers
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        }
        if provider.auth_strategy == AuthStrategy.bearer and provider.api_key_ref:
            headers["x-api-key"] = provider.api_key_ref
        elif (
            provider.auth_strategy == AuthStrategy.api_key_header
            and provider.api_key_ref
        ):
            headers["x-api-key"] = provider.api_key_ref

        # Formulate Payload
        # Try to resolve model from request payload first, then model map, then fallback to preferred model
        upstream_model = request.payload.get("model")
        if not upstream_model and request.preferred_model:
            upstream_model = provider.model_map.get(
                request.preferred_model, request.preferred_model
            )
        if not upstream_model:
            upstream_model = (
                list(provider.model_map.values())[0]
                if provider.model_map
                else "claude-3-5-sonnet-20241022"
            )

        # Extract system messages for Anthropic (Anthropic passes system prompts separately)
        system_content = []
        filtered_messages = []
        for msg in request.payload.get("messages", []):
            if msg.get("role") == "system":
                system_content.append(msg.get("content", ""))
            else:
                filtered_messages.append({
                    "role": msg.get("role"),
                    "content": msg.get("content"),
                })

        body = {
            "model": upstream_model,
            "messages": filtered_messages,
            "stream": request.stream,
        }

        if system_content:
            body["system"] = "\n".join(system_content)

        # Set default parameters: max_tokens, temperature
        body["max_tokens"] = request.payload.get("max_tokens", 1024)
        if "temperature" in request.payload:
            body["temperature"] = request.payload["temperature"]

        # Merge custom properties
        for k, v in request.payload.items():
            if k not in ("messages", "model", "stream", "max_tokens", "temperature", "system"):
                body[k] = v

        return url, headers, body

    async def invoke(self, request: RouteRequest, provider: ProviderConfig) -> RouteResult:
        """Invoke the Anthropic endpoint synchronously (blocking)."""
        url, headers, body = self._prepare_request(request, provider)
        timeout = httpx.Timeout(
            provider.timeout_seconds or 30.0, connect=5.0
        )

        start_time = time.perf_counter()
        try:
            response = await self.client.post(
                url, json=body, headers=headers, timeout=timeout
            )
            latency_ms = int((time.perf_counter() - start_time) * 1000)

            if response.status_code != 200:
                return RouteResult(
                    request_id=request.request_id,
                    provider_id=provider.provider_id,
                    upstream_model=body.get("model"),
                    normalized_model=request.preferred_model,
                    success=False,
                    fallback_used=False,
                    fallback_reason=FallbackReason.provider_error,
                    latency_ms=latency_ms,
                    raw_response_meta={
                        "status_code": response.status_code,
                        "error_body": response.text,
                    },
                )

            data = response.json()
            content_blocks = data.get("content", [])
            content = ""
            if content_blocks:
                content = "".join([block.get("text", "") for block in content_blocks if block.get("type") == "text"])

            usage = data.get("usage", {})
            token_usage = {
                "prompt_tokens": usage.get("input_tokens", 0),
                "completion_tokens": usage.get("output_tokens", 0),
                "total_tokens": usage.get("input_tokens", 0) + usage.get("output_tokens", 0),
            }

            return RouteResult(
                request_id=request.request_id,
                provider_id=provider.provider_id,
                upstream_model=data.get("model", body.get("model")),
                normalized_model=request.preferred_model,
                success=True,
                fallback_used=False,
                fallback_reason=FallbackReason.none,
                latency_ms=latency_ms,
                token_usage=token_usage,
                raw_response_meta={
                    "id": data.get("id"),
                    "type": data.get("type"),
                    "role": data.get("role"),
                    "content": content,
                    "stop_reason": data.get("stop_reason") or "none",
                },
            )
        except (httpx.TimeoutException, httpx.ConnectError) as e:
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            return RouteResult(
                request_id=request.request_id,
                provider_id=provider.provider_id,
                upstream_model=body.get("model"),
                normalized_model=request.preferred_model,
                success=False,
                fallback_used=False,
                fallback_reason=FallbackReason.timeout,
                latency_ms=latency_ms,
                raw_response_meta={"error": str(e)},
            )
        except Exception as e:
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            return RouteResult(
                request_id=request.request_id,
                provider_id=provider.provider_id,
                upstream_model=body.get("model"),
                normalized_model=request.preferred_model,
                success=False,
                fallback_used=False,
                fallback_reason=FallbackReason.provider_error,
                latency_ms=latency_ms,
                raw_response_meta={"error": str(e)},
            )

    async def invoke_stream(
        self, request: RouteRequest, provider: ProviderConfig
    ) -> AsyncIterator[dict]:
        """Invoke Anthropic stream endpoint and stream back standardized token chunks."""
        url, headers, body = self._prepare_request(request, provider)
        timeout = httpx.Timeout(
            provider.timeout_seconds or 30.0, connect=5.0
        )
        body["stream"] = True

        req = self.client.build_request("POST", url, json=body, headers=headers)
        response = await self.client.send(req, stream=True, timeout=timeout)

        try:
            if response.status_code != 200:
                await response.aread()
                raise httpx.HTTPStatusError(
                    f"Upstream stream request failed with status {response.status_code}",
                    request=req,
                    response=response,
                )

            async for line in response.aiter_lines():
                line = line.strip()
                if not line:
                    continue
                if line.startswith("data: "):
                    data_str = line[len("data: ") :].strip()
                    try:
                        chunk_data = json.loads(data_str)
                        event_type = chunk_data.get("type")
                        if event_type == "content_block_delta":
                            delta = chunk_data.get("delta", {})
                            text = delta.get("text")
                            if text is not None:
                                yield {"content": text, "finish_reason": None}
                        elif event_type == "message_delta":
                            delta = chunk_data.get("delta", {})
                            finish_reason = delta.get("stop_reason")
                            if finish_reason is not None:
                                yield {"content": "", "finish_reason": finish_reason}
                    except json.JSONDecodeError:
                        continue
        finally:
            await response.aclose()
