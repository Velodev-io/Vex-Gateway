"""Request Router.

Selects the target provider adapter based on config priorities, capabilities, and health.
"""

import json
import time
from typing import Any, AsyncIterator

from fastapi import HTTPException, status
import httpx

from vexgateway.config import get_settings
from vexgateway.core.adapter_base import ProviderAdapter
from vexgateway.core.health_monitor import HealthMonitor
from vexgateway.core.provider_adapters import (
    AnthropicCompatibleAdapter,
    LocalGatewayAdapter,
    OpenAICompatibleAdapter,
    VercelGatewayAdapter,
)
from vexgateway.core.provider_adapters.retry_manager import RetryManager
from vexgateway.core.provider_registry import ProviderRegistry
from vexgateway.core.usage_meter import UsageMeter
from vexgateway.models import (
    FallbackReason,
    ProviderConfig,
    ProviderHealthStatus,
    ProviderType,
    RouteRequest,
    RouteResult,
)


class Router:
    """Selects, prioritizes, and routes requests to active and healthy provider adapters."""

    def __init__(
        self,
        registry: ProviderRegistry,
        health_monitor: HealthMonitor,
        http_client: httpx.AsyncClient,
        usage_meter: UsageMeter = None,
    ):
        self.registry = registry
        self.health_monitor = health_monitor
        self.http_client = http_client
        self.usage_meter = usage_meter

    async def resolve_candidates(
        self, request: RouteRequest
    ) -> list[ProviderConfig]:
        """Resolve enabled providers matching task type capability and preferred model mapping."""
        # 1. Fetch enabled only
        providers = await self.registry.list_providers(enabled_only=True)

        # 2. Filter by task type matching capabilities
        candidates = [
            p
            for p in providers
            if request.task_type.value in p.capabilities
        ]

        # 3. Filter by preferred model (if specified)
        if request.preferred_model:
            candidates = [
                p
                for p in candidates
                if request.preferred_model in p.model_map
            ]

        return candidates

    async def prioritize_candidates(
        self, candidates: list[ProviderConfig]
    ) -> list[ProviderConfig]:
        """Filter out unavailable providers and sort by health status and priority."""
        prioritized = []
        for p in candidates:
            status_health = await self.health_monitor.get_provider_status(
                p.provider_id
            )
            if status_health == ProviderHealthStatus.unavailable:
                continue
            prioritized.append((status_health, p))

        # Sort: healthy (0) before degraded (1), then by priority ascending
        def sort_key(item):
            status_val, p = item
            health_order = 0 if status_val == ProviderHealthStatus.healthy else 1
            return (health_order, p.priority)

        prioritized.sort(key=sort_key)
        return [p for status_val, p in prioritized]

    def get_adapter(self, provider_type: ProviderType) -> ProviderAdapter:
        """Resolve and instantiate the correct adapter class for provider_type."""
        if provider_type == ProviderType.openai_compatible:
            return OpenAICompatibleAdapter(self.http_client)
        elif provider_type == ProviderType.anthropic_compatible:
            return AnthropicCompatibleAdapter(self.http_client)
        elif provider_type == ProviderType.local_gateway:
            return LocalGatewayAdapter(self.http_client)
        elif provider_type == ProviderType.vercel_gateway:
            return VercelGatewayAdapter(self.http_client)
        else:
            raise ValueError(f"Unknown provider type: {provider_type}")

    async def route(self, request: RouteRequest) -> RouteResult:
        """Execute non-streaming request against resolved providers with fallback support."""
        # 1. Resolve candidates
        provider_id = request.metadata.get("provider_id") or request.payload.get(
            "provider_id"
        )

        if provider_id:
            provider = await self.registry.get_provider(provider_id)
            if not provider:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Provider '{provider_id}' not found.",
                )
            if not provider.enabled:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Provider '{provider_id}' is not enabled.",
                )
            if not await self.health_monitor.is_provider_available(provider_id):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Provider is marked as unavailable due to repeated failures",
                )
            candidates = [provider]
        else:
            candidates = await self.resolve_candidates(request)
            candidates = await self.prioritize_candidates(candidates)

        if not candidates:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active or healthy providers found matching capabilities/preferred model.",
            )

        primary_provider = candidates[0]

        async def invoke_provider(p: ProviderConfig) -> RouteResult:
            adapter = self.get_adapter(p.provider_type)
            retry_mgr = RetryManager(max_retries=p.max_retries)
            start_time = time.perf_counter()

            res = await retry_mgr.invoke_with_retry(
                lambda: adapter.invoke(request, p),
                request,
                timeout_seconds=float(p.timeout_seconds or 30.0),
            )
            lat_ms = res.latency_ms or int(
                (time.perf_counter() - start_time) * 1000
            )
            res.latency_ms = lat_ms

            # Log record check
            await self.health_monitor.record_attempt(
                p.provider_id, res.success, lat_ms
            )
            return res

        # Call primary
        primary_result = await invoke_provider(primary_provider)
        if primary_result.success:
            if self.usage_meter and get_settings().vexgateway_enable_usage_metering:
                await self.usage_meter.record_usage(request, primary_result)
            return primary_result

        # Check fallback
        if not request.allow_fallback or len(candidates) <= 1:
            primary_result.fallback_reason = (
                FallbackReason.unavailable
                if not request.allow_fallback
                else primary_result.fallback_reason
            )
            if self.usage_meter and get_settings().vexgateway_enable_usage_metering:
                await self.usage_meter.record_usage(request, primary_result)
            return primary_result

        # Fallback loop
        for fallback_provider in candidates[1:]:
            fallback_result = await invoke_provider(fallback_provider)
            fallback_result.fallback_used = True
            if primary_result.fallback_reason == FallbackReason.timeout:
                fallback_result.fallback_reason = FallbackReason.timeout
            else:
                fallback_result.fallback_reason = FallbackReason.provider_error

            if fallback_result.success:
                if (
                    self.usage_meter
                    and get_settings().vexgateway_enable_usage_metering
                ):
                    await self.usage_meter.record_usage(request, fallback_result)
                return fallback_result

        # All candidates failed
        if self.usage_meter and get_settings().vexgateway_enable_usage_metering:
            await self.usage_meter.record_usage(request, primary_result)
        return primary_result

    async def route_stream(
        self, request: RouteRequest
    ) -> AsyncIterator[dict]:
        """Execute stream request against resolved providers yielding token chunks."""
        # Resolve candidates
        provider_id = request.metadata.get("provider_id") or request.payload.get(
            "provider_id"
        )

        if provider_id:
            provider = await self.registry.get_provider(provider_id)
            if not provider:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Provider '{provider_id}' not found.",
                )
            if not provider.enabled:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Provider '{provider_id}' is not enabled.",
                )
            if not await self.health_monitor.is_provider_available(provider_id):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Provider is marked as unavailable due to repeated failures",
                )
            candidates = [provider]
        else:
            candidates = await self.resolve_candidates(request)
            candidates = await self.prioritize_candidates(candidates)

        if not candidates:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active or healthy providers found matching capabilities/preferred model.",
            )

        for provider in candidates:
            adapter = self.get_adapter(provider.provider_type)
            start_time = time.perf_counter()
            success = False
            yielded_any = False
            completion_chunks = []

            try:
                async for chunk in adapter.invoke_stream(request, provider):
                    if not yielded_any:
                        yielded_any = True
                        success = True
                    if "content" in chunk and chunk["content"]:
                        completion_chunks.append(chunk["content"])
                    yield chunk

                lat_ms = int((time.perf_counter() - start_time) * 1000)
                await self.health_monitor.record_attempt(
                    provider.provider_id, True, lat_ms
                )

                # Record usage for successful stream
                if (
                    self.usage_meter
                    and get_settings().vexgateway_enable_usage_metering
                ):
                    # Estimate prompt/completion tokens
                    prompt_text = ""
                    for msg in request.payload.get("messages", []):
                        prompt_text += msg.get("content", "")
                    prompt_toks = max(1, len(prompt_text) // 4)

                    comp_text = "".join(completion_chunks)
                    comp_toks = max(1, len(comp_text) // 4)

                    res_model = (
                        provider.model_map.get(request.preferred_model)
                        or request.preferred_model
                        or "stream-model"
                    )

                    stream_result = RouteResult(
                        request_id=request.request_id,
                        provider_id=provider.provider_id,
                        upstream_model=res_model,
                        normalized_model=request.preferred_model,
                        success=True,
                        fallback_used=provider != candidates[0],
                        fallback_reason=(
                            FallbackReason.none
                            if provider == candidates[0]
                            else FallbackReason.provider_error
                        ),
                        latency_ms=lat_ms,
                        token_usage={
                            "prompt_tokens": prompt_toks,
                            "completion_tokens": comp_toks,
                            "total_tokens": prompt_toks + comp_toks,
                        },
                    )
                    await self.usage_meter.record_usage(request, stream_result)
                break

            except Exception as e:
                lat_ms = int((time.perf_counter() - start_time) * 1000)
                await self.health_monitor.record_attempt(
                    provider.provider_id, False, lat_ms
                )

                # If connection has already started sending chunks, we cannot fall back
                if yielded_any or not request.allow_fallback or provider == candidates[-1]:
                    if yielded_any:
                        yield {"error": str(e)}
                    else:
                        raise e
                    break
                # Otherwise try next provider in list
                continue
