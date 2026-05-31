"""Provider Registry Service.

Manages, stores, retrieves, and maps configured AI providers and their model maps.
"""

from datetime import datetime, timezone
from vexgateway import db
from vexgateway.config import get_settings
from vexgateway.models import (
    CreateProviderRequest,
    ProviderConfig,
    UpdateProviderRequest,
)


class ProviderRegistryError(Exception):
    """Base exception for ProviderRegistry operations."""

    pass


class ProviderDuplicateError(ProviderRegistryError):
    """Exception raised when a provider_id already exists."""

    pass


class ProviderNotFoundError(ProviderRegistryError):
    """Exception raised when a provider configuration cannot be found."""

    pass


class ProviderRegistry:
    """Service layer managing configurations of downstream AI providers."""

    def __init__(self, db_path: str):
        self.db_path = db_path

    async def create_provider(self, request: CreateProviderRequest) -> ProviderConfig:
        """Create a new provider record in the database."""
        settings = get_settings()

        # Fall back to default settings values if not specified
        timeout = (
            request.timeout_seconds
            if request.timeout_seconds is not None
            else settings.vexgateway_default_timeout_seconds
        )
        retries = (
            request.max_retries
            if request.max_retries is not None
            else settings.vexgateway_default_max_retries
        )

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        provider = ProviderConfig(
            provider_id=request.provider_id,
            provider_type=request.provider_type,
            base_url=request.base_url,
            auth_strategy=request.auth_strategy,
            api_key_ref=request.api_key_ref,
            enabled=request.enabled,
            priority=request.priority,
            model_map=request.model_map,
            capabilities=request.capabilities,
            timeout_seconds=timeout,
            max_retries=retries,
            created_at=now,
            updated_at=now,
        )

        try:
            await db.insert_provider(self.db_path, provider)
            return provider
        except ValueError as e:
            raise ProviderDuplicateError(
                f"Provider with id '{request.provider_id}' already exists."
            ) from e

    async def get_provider(self, provider_id: str) -> ProviderConfig | None:
        """Retrieve a provider configuration by provider_id."""
        return await db.get_provider_by_id(self.db_path, provider_id)

    async def list_providers(self, enabled_only: bool = False) -> list[ProviderConfig]:
        """List provider configurations optionally filtering for active ones."""
        return await db.list_providers(self.db_path, enabled_only)

    async def update_provider(
        self, provider_id: str, request: UpdateProviderRequest
    ) -> ProviderConfig | None:
        """Update provider metadata fields."""
        fields = request.model_dump(exclude_unset=True)
        updated = await db.update_provider(self.db_path, provider_id, fields)
        if updated is None:
            raise ProviderNotFoundError(f"Provider with id '{provider_id}' not found.")
        return updated

    async def delete_provider(self, provider_id: str) -> bool:
        """Delete a provider configuration by ID."""
        deleted = await db.delete_provider(self.db_path, provider_id)
        if not deleted:
            raise ProviderNotFoundError(f"Provider with id '{provider_id}' not found.")
        return True
