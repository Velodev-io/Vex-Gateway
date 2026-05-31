"""OpenAI-Compatible Adapter.

Implements standard OpenAI API payloads, token parsing, and completions endpoints.
"""

import json
import time
from typing import AsyncIterator
import httpx

from vexgateway.core.adapter_base import ProviderAdapter
from vexgateway.models import (
    AuthStrategy,
    FallbackReason,
    ProviderConfig,
    RouteRequest,
    RouteResult,
)


class OpenAICompatibleAdapter(ProviderAdapter):
    """Adapter translating VexGateway schema to OpenAI chat completion requests."""

    def __init__(self, http_client: httpx.AsyncClient):
        self.client = http_client

    def _prepare_request(
        self, request: RouteRequest, provider: ProviderConfig
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        """Resolve request endpoint URL, headers, and body payload."""
        # 1. Resolve Endpoint URL
        url = f"{provider.base_url.rstrip('/')}/chat/completions"

        # 2. Configure Authentication Headers
        headers = {"Content-Type": "application/json"}
        if provider.auth_strategy == AuthStrategy.bearer and provider.api_key_ref:
            headers["Authorization"] = f"Bearer {provider.api_key_ref}"
        elif (
            provider.auth_strategy == AuthStrategy.api_key_header
            and provider.api_key_ref
        ):
            headers["X-Api-Key"] = provider.api_key_ref

        # 3. Formulate Payload
        # Try to resolve model from request payload first, then model map, then fallback to preferred model
        upstream_model = request.payload.get("model")
        if not upstream_model and request.preferred_model:
            upstream_model = provider.model_map.get(
                request.preferred_model, request.preferred_model
            )
        if not upstream_model:
            # If nothing is resolved, try taking the first target in the provider model map
            upstream_model = (
                list(provider.model_map.values())[0]
                if provider.model_map
                else "default-model"
            )

        body = {
            "model": upstream_model,
            "messages": request.payload.get("messages", []),
            "stream": request.stream,
        }

        # Inject optional parameters if they are in request.payload
        if "max_tokens" in request.payload:
            body["max_tokens"] = request.payload["max_tokens"]
        if "temperature" in request.payload:
            body["temperature"] = request.payload["temperature"]

        # If there are additional custom properties in the payload, merge them in (except messages/model/stream)
        for k, v in request.payload.items():
            if k not in ("messages", "model", "stream", "max_tokens", "temperature"):
                body[k] = v

        return url, headers, body

    async def invoke(self, request: RouteRequest, provider: ProviderConfig) -> RouteResult:
        """Invoke the OpenAI-compatible endpoint synchronously (non-streaming)."""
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
            choices = data.get("choices", [])
            content = ""
            finish_reason = "none"

            if choices:
                message = choices[0].get("message", {})
                content = message.get("content", "")
                finish_reason = choices[0].get("finish_reason") or "none"

            usage = data.get("usage", {})
            token_usage = {
                "prompt_tokens": usage.get("prompt_tokens", 0),
                "completion_tokens": usage.get("completion_tokens", 0),
                "total_tokens": usage.get("total_tokens", 0),
            }

            # Return success RouteResult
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
                    "object": data.get("object"),
                    "created": data.get("created"),
                    "content": content,
                    "finish_reason": finish_reason,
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
        """Invoke OpenAI-compatible endpoint and stream back standardized token chunks."""
        url, headers, body = self._prepare_request(request, provider)
        timeout = httpx.Timeout(
            provider.timeout_seconds or 30.0, connect=5.0
        )

        # Make sure stream is explicitly requested
        body["stream"] = True

        # Send request and stream responses
        req = self.client.build_request("POST", url, json=body, headers=headers)
        response = await self.client.send(req, stream=True, timeout=timeout)

        try:
            if response.status_code != 200:
                # Read response text and raise exception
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
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk_data = json.loads(data_str)
                        choices = chunk_data.get("choices", [])
                        if choices:
                            delta = choices[0].get("delta", {})
                            content = delta.get("content")
                            finish_reason = choices[0].get("finish_reason")
                            if content is not None or finish_reason is not None:
                                yield {
                                    "content": content or "",
                                    "finish_reason": finish_reason,
                                }
                    except json.JSONDecodeError:
                        continue
        finally:
            await response.aclose()
