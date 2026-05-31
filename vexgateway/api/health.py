"""Health reporting API.

Provides service health checks, database status, and active provider health states.
"""

from fastapi import APIRouter, Depends, HTTPException, status

from vexgateway import db
from vexgateway.api.providers import get_registry
from vexgateway.config import get_settings
from vexgateway.core.provider_registry import ProviderRegistry
from vexgateway.db import check_db
from vexgateway.models import ProviderHealthStatus

# Define router without a prefix so we can mount both /health and /providers routes
router = APIRouter(tags=["health"])


@router.get("/health/live", status_code=status.HTTP_200_OK)
async def get_live():
    """Liveness probe. Indicates if the service process is up."""
    return {"status": "ok", "service": "vexgateway", "kind": "liveness"}


@router.get("/health/ready", status_code=status.HTTP_200_OK)
async def get_ready():
    """Readiness probe. Checks local database availability."""
    settings = get_settings()
    is_ready = await check_db(settings.vexgateway_db_path)
    if not is_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "error",
                "service": "vexgateway",
                "kind": "readiness",
                "database": "error",
            },
        )
    return {
        "status": "ok",
        "service": "vexgateway",
        "kind": "readiness",
        "database": "ok",
    }


@router.get("/providers/health", status_code=status.HTTP_200_OK)
async def get_providers_health(
    unhealthy_only: bool = False,
    registry: ProviderRegistry = Depends(get_registry),
):
    """Retrieve health statistics and status for all configured providers."""
    settings = get_settings()
    providers = await registry.list_providers()
    
    # Load all health states from SQLite
    health_list = await db.list_provider_health(settings.vexgateway_db_path)
    health_map = {h.provider_id: h for h in health_list}

    results = []
    for provider in providers:
        health = health_map.get(provider.provider_id)
        if health:
            status_val = health.status
            error_rate = health.error_rate
            avg_latency = health.avg_latency_ms
            consecutive = health.consecutive_failures
            last_check = health.last_check_at.isoformat()
        else:
            status_val = ProviderHealthStatus.healthy
            error_rate = 0.0
            avg_latency = 0.0
            consecutive = 0
            last_check = provider.created_at.isoformat()

        # Apply unhealthy filter if requested
        if unhealthy_only and status_val == ProviderHealthStatus.healthy:
            continue

        results.append(
            {
                "provider_id": provider.provider_id,
                "status": status_val,
                "error_rate": error_rate,
                "avg_latency_ms": avg_latency,
                "consecutive_failures": consecutive,
                "last_check_at": last_check,
            }
        )

    return {"providers": results}
