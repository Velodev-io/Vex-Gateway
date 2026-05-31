"""Completions routing API.

Accepts normalized RouteRequest payloads, coordinates execution, and returns RouteResult.
"""

import json
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from vexgateway.api.providers import get_registry
from vexgateway.core.provider_registry import ProviderRegistry
from vexgateway.core.router import Router
from vexgateway.models import RouteRequest


router = APIRouter(prefix="/route", tags=["route"])


@router.post("")
async def route_request(
    request: RouteRequest,
    fastapi_req: Request,
    registry: ProviderRegistry = Depends(get_registry),
):
    """Route request using Router, resolving candidate providers and tracking metrics."""
    http_client = fastapi_req.app.state.http_client
    health_monitor = fastapi_req.app.state.health_monitor
    usage_meter = fastapi_req.app.state.usage_meter

    router_instance = Router(registry, health_monitor, http_client, usage_meter)

    if request.stream:

        async def stream_generator():
            try:
                async for chunk in router_instance.route_stream(request):
                    yield f"data: {json.dumps(chunk)}\n\n"
            except Exception as e:
                yield f"data: {json.dumps({'error': str(e)})}\n\n"

        return StreamingResponse(
            stream_generator(), media_type="text/event-stream"
        )
    else:
        result = await router_instance.route(request)
        return result
