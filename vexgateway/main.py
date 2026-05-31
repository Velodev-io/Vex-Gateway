"""Main entrypoint for the VexGateway service.

Defines the FastAPI application instance, registers routers, and sets up middleware.
"""

import contextlib
import httpx
import uvicorn
from fastapi import FastAPI

from vexgateway.api.health import router as health_router
from vexgateway.api.providers import router as providers_router
from vexgateway.api.route import router as route_router
from vexgateway.api.usage import router as usage_router
from vexgateway.config import get_settings
from vexgateway.core.health_monitor import HealthMonitor
from vexgateway.core.usage_meter import UsageMeter
from vexgateway.db import init_db


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle events manager for the FastAPI application."""
    settings = get_settings()
    # Initialize the database and table schemas
    await init_db(settings.vexgateway_db_path)
    
    # Initialize and share the health monitor
    app.state.health_monitor = HealthMonitor(settings.vexgateway_db_path)
    
    # Initialize and share the usage meter
    app.state.usage_meter = UsageMeter(settings.vexgateway_db_path)
    
    # Initialize and share the http client
    async with httpx.AsyncClient() as client:
        app.state.http_client = client
        yield


app = FastAPI(
    title="VexGateway",
    version="0.1.0",
    description="Unified AI provider gateway for Vexon OS",
    lifespan=lifespan,
)

# Register endpoints routers
app.include_router(health_router)
app.include_router(providers_router)
app.include_router(route_router)
app.include_router(usage_router)


@app.get("/")
async def root():
    """Service metadata root check."""
    return {
        "service": "vexgateway",
        "version": "0.1.0",
        "description": "Unified AI provider gateway for Vexon OS",
    }


if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run(
        "vexgateway.main:app",
        host="127.0.0.1",
        port=settings.vexgateway_port,
        log_level=settings.vexgateway_log_level.lower(),
        reload=True,
    )
