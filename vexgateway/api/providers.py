"""Providers management API.

Handles creation, retrieval, updates, and deletion of upstream AI provider configs.
"""

from fastapi import APIRouter, Depends, HTTPException, Response, status

from vexgateway.config import get_settings
from vexgateway.core.provider_registry import (
    ProviderDuplicateError,
    ProviderNotFoundError,
    ProviderRegistry,
)
from vexgateway.models import (
    CreateProviderRequest,
    ProviderConfig,
    UpdateProviderRequest,
)

router = APIRouter(prefix="/providers", tags=["providers"])


def get_registry() -> ProviderRegistry:
    """Dependency to retrieve the ProviderRegistry instance."""
    settings = get_settings()
    return ProviderRegistry(settings.vexgateway_db_path)


@router.post(
    "", response_model=ProviderConfig, status_code=status.HTTP_201_CREATED
)
async def create_provider(
    request: CreateProviderRequest,
    registry: ProviderRegistry = Depends(get_registry),
):
    """Register a new AI provider."""
    try:
        return await registry.create_provider(request)
    except ProviderDuplicateError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(e)
        )


@router.get("", response_model=list[ProviderConfig])
async def list_providers(
    enabled_only: bool = False,
    registry: ProviderRegistry = Depends(get_registry),
):
    """List all configured AI providers."""
    return await registry.list_providers(enabled_only=enabled_only)


@router.get("/{provider_id}", response_model=ProviderConfig)
async def get_provider(
    provider_id: str, registry: ProviderRegistry = Depends(get_registry)
):
    """Retrieve a single AI provider configuration."""
    provider = await registry.get_provider(provider_id)
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider '{provider_id}' not found.",
        )
    return provider


@router.patch("/{provider_id}", response_model=ProviderConfig)
async def update_provider(
    provider_id: str,
    request: UpdateProviderRequest,
    registry: ProviderRegistry = Depends(get_registry),
):
    """Update metadata fields of an existing provider configuration."""
    try:
        return await registry.update_provider(provider_id, request)
    except ProviderNotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(e)
        )


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(
    provider_id: str, registry: ProviderRegistry = Depends(get_registry)
):
    """Remove a provider configuration."""
    try:
        await registry.delete_provider(provider_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except ProviderNotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(e)
        )
