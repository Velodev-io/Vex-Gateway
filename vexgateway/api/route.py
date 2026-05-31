"""Completions routing API.

Accepts normalized RouteRequest payloads, coordinates execution, and returns RouteResult.
"""

import json
import time
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, StreamingResponse

from vexgateway.api.providers import get_registry
from vexgateway.core.fallback_manager import FallbackManager
from vexgateway.core.provider_adapters.openai_compatible import (
    OpenAICompatibleAdapter,
)
from vexgateway.core.provider_registry import ProviderRegistry
from vexgateway.models import RouteRequest, RouteResult

router = APIRouter(prefix="/route", tags=["route"])


@router.post("")
async def route_request(
    request: RouteRequest,
    fastapi_req: Request,
    registry: ProviderRegistry = Depends(get_registry),
):
    """Route request using RetryManager, FallbackManager, and HealthMonitor."""
    # 1. Resolve Provider ID from metadata or payload
    provider_id = request.metadata.get("provider_id") or request.payload.get(
        "provider_id"
    )
    if not provider_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Provider ID must be specified in metadata or payload.",
        )

    # 2. Load Provider configuration from Registry
    provider = await registry.get_provider(provider_id)
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider '{provider_id}' not found.",
        )

    # 3. Check if Provider is enabled
    if not provider.enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider '{provider_id}' is not enabled.",
        )

    # 4. Check if Provider is available via HealthMonitor
    health_monitor = fastapi_req.app.state.health_monitor
    if not await health_monitor.is_provider_available(provider_id):
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "ProviderUnavailable",
                "message": "Provider is marked as unavailable due to repeated failures",
            },
        )

    # 5. Instantiate adapter using shared client
    http_client = fastapi_req.app.state.http_client
    adapter = OpenAICompatibleAdapter(http_client)

    # 6. Execute Routing (Streaming vs Blocking)
    if request.stream:

        async def stream_generator():
            start_time = time.perf_counter()
            success = False
            try:
                async for chunk in adapter.invoke_stream(request, provider):
                    success = True  # Connection and stream successfully established
                    yield f"data: {json.dumps(chunk)}\n\n"
            except Exception as e:
                yield f"data: {json.dumps({'error': str(e)})}\n\n"
            finally:
                latency_ms = int((time.perf_counter() - start_time) * 1000)
                await health_monitor.record_attempt(provider_id, success, latency_ms)

        return StreamingResponse(
            stream_generator(), media_type="text/event-stream"
        )
    else:
        start_time = time.perf_counter()
        fallback_mgr = FallbackManager(registry)
        result = await fallback_mgr.invoke_with_fallback(request, provider_id, adapter)

        latency_ms = result.latency_ms or int(
            (time.perf_counter() - start_time) * 1000
        )

        # Record health attempt for the primary provider
        await health_monitor.record_attempt(provider_id, result.success, latency_ms)

        # If a fallback provider was utilized, record attempt on that provider as well
        if result.provider_id != provider_id:
            await health_monitor.record_attempt(
                result.provider_id, result.success, latency_ms
            )

        return result
