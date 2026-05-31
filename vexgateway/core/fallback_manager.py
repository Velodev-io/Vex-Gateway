"""Fallback Manager.

Coordinates retry policies and executes failover routing to fallback providers.
"""

from vexgateway.core.adapter_base import ProviderAdapter
from vexgateway.core.provider_adapters.retry_manager import RetryManager
from vexgateway.core.provider_registry import ProviderRegistry
from vexgateway.models import FallbackReason, RouteRequest, RouteResult


class FallbackManager:
    """Manages routing fallbacks to alternative providers when primary fails."""

    def __init__(self, registry: ProviderRegistry):
        self.registry = registry

    async def invoke_with_fallback(
        self,
        request: RouteRequest,
        primary_provider_id: str,
        adapter: ProviderAdapter,
    ) -> RouteResult:
        """Call the primary provider (with retries); fall back to secondary on failure."""
        primary_provider = await self.registry.get_provider(primary_provider_id)
        if not primary_provider:
            return RouteResult(
                request_id=request.request_id,
                provider_id=primary_provider_id,
                success=False,
                fallback_reason=FallbackReason.unavailable,
                raw_response_meta={"error": f"Primary provider '{primary_provider_id}' not found."},
            )

        # Helper to execute a provider invocation using RetryManager
        async def invoke_provider(provider) -> RouteResult:
            retry_mgr = RetryManager(max_retries=provider.max_retries)
            return await retry_mgr.invoke_with_retry(
                lambda: adapter.invoke(request, provider),
                request,
                timeout_seconds=float(provider.timeout_seconds or 30.0),
            )

        # 1. If fallback is explicitly disabled, call primary with retry and return immediately
        if not request.allow_fallback:
            return await invoke_provider(primary_provider)

        # 2. Call the primary provider
        primary_result = await invoke_provider(primary_provider)
        if primary_result.success:
            return primary_result

        # 3. Primary failed. Retrieve candidates for fallback
        enabled_providers = await self.registry.list_providers(enabled_only=True)
        fallback_candidates = [
            p for p in enabled_providers if p.provider_id != primary_provider_id
        ]

        if not fallback_candidates:
            # Update primary failure to reflect that no fallback was available
            primary_result.fallback_reason = FallbackReason.unavailable
            return primary_result

        # Select the next lowest priority candidate (first in registry list)
        fallback_provider = fallback_candidates[0]

        # 4. Call the fallback provider
        fallback_result = await invoke_provider(fallback_provider)
        
        # Mark details showing that fallback was successfully utilized
        fallback_result.fallback_used = True
        
        # Propagate the primary provider's failure reason as the fallback trigger reason
        if primary_result.fallback_reason == FallbackReason.timeout:
            fallback_result.fallback_reason = FallbackReason.timeout
        else:
            fallback_result.fallback_reason = FallbackReason.provider_error

        return fallback_result
