"""Test cases for the Provider Registry.

Verifies configuration loading, updates, model mapping, and active/inactive state filters.
"""

import os
import tempfile
import pytest
import pytest_asyncio

from vexgateway.core.provider_registry import (
    ProviderDuplicateError,
    ProviderNotFoundError,
    ProviderRegistry,
)
from vexgateway.db import init_db
from vexgateway.models import (
    AuthStrategy,
    CreateProviderRequest,
    ProviderType,
    UpdateProviderRequest,
)


@pytest_asyncio.fixture
async def temp_db_path():
    """Fixture providing a clean initialized SQLite file path for each test."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    await init_db(path)
    yield path
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


@pytest.mark.asyncio
async def test_create_and_get_provider(temp_db_path):
    """Test creating a provider and retrieving it by ID."""
    registry = ProviderRegistry(temp_db_path)

    request = CreateProviderRequest(
        provider_id="test-openai",
        provider_type=ProviderType.openai_compatible,
        base_url="https://api.openai.com/v1",
        auth_strategy=AuthStrategy.bearer,
        api_key_ref="OPENAI_API_KEY",
        priority=10,
        model_map={"smart": "gpt-4"},
        capabilities=["chat"],
        timeout_seconds=45,
        max_retries=2,
    )

    created = await registry.create_provider(request)
    assert created.provider_id == "test-openai"
    assert created.timeout_seconds == 45
    assert created.max_retries == 2

    retrieved = await registry.get_provider("test-openai")
    assert retrieved is not None
    assert retrieved.provider_id == "test-openai"
    assert retrieved.base_url == "https://api.openai.com/v1"
    assert retrieved.auth_strategy == AuthStrategy.bearer
    assert retrieved.priority == 10
    assert retrieved.model_map == {"smart": "gpt-4"}
    assert retrieved.capabilities == ["chat"]


@pytest.mark.asyncio
async def test_create_provider_defaults(temp_db_path):
    """Test default values fall back to settings values when omitted on creation."""
    registry = ProviderRegistry(temp_db_path)

    request = CreateProviderRequest(
        provider_id="test-defaults",
        provider_type=ProviderType.local_gateway,
        base_url="http://localhost:8000",
        auth_strategy=AuthStrategy.none,
    )

    created = await registry.create_provider(request)
    # Check that settings fallbacks were applied (default 30 seconds and 1 retry)
    assert created.timeout_seconds == 30
    assert created.max_retries == 1


@pytest.mark.asyncio
async def test_duplicate_provider_id_error(temp_db_path):
    """Test unique constraint violation on duplicate provider_id creation."""
    registry = ProviderRegistry(temp_db_path)

    request = CreateProviderRequest(
        provider_id="dup-id",
        provider_type=ProviderType.vercel_gateway,
        base_url="http://localhost:8000",
        auth_strategy=AuthStrategy.none,
    )

    await registry.create_provider(request)

    with pytest.raises(ProviderDuplicateError):
        await registry.create_provider(request)


@pytest.mark.asyncio
async def test_list_providers_ordering_and_filter(temp_db_path):
    """Test listing providers and verifying sorting/filtering by enabled status."""
    registry = ProviderRegistry(temp_db_path)

    p1 = CreateProviderRequest(
        provider_id="z-first",
        provider_type=ProviderType.local_gateway,
        base_url="http://localhost:8000",
        auth_strategy=AuthStrategy.none,
        enabled=True,
        priority=50,
    )
    p2 = CreateProviderRequest(
        provider_id="a-second",
        provider_type=ProviderType.openai_compatible,
        base_url="http://localhost:8000",
        auth_strategy=AuthStrategy.none,
        enabled=True,
        priority=10,  # Lower priority value takes sorting precedence
    )
    p3 = CreateProviderRequest(
        provider_id="disabled-one",
        provider_type=ProviderType.vercel_gateway,
        base_url="http://localhost:8000",
        auth_strategy=AuthStrategy.none,
        enabled=False,
        priority=5,
    )

    await registry.create_provider(p1)
    await registry.create_provider(p2)
    await registry.create_provider(p3)

    # List all
    all_providers = await registry.list_providers(enabled_only=False)
    assert len(all_providers) == 3
    # Enabled should be first. For enabled ones: a-second (priority 10) then z-first (priority 50).
    assert all_providers[0].provider_id == "a-second"
    assert all_providers[1].provider_id == "z-first"
    assert all_providers[2].provider_id == "disabled-one"

    # List enabled only
    enabled_providers = await registry.list_providers(enabled_only=True)
    assert len(enabled_providers) == 2
    assert enabled_providers[0].provider_id == "a-second"
    assert enabled_providers[1].provider_id == "z-first"


@pytest.mark.asyncio
async def test_update_provider(temp_db_path):
    """Test updating fields of an existing provider."""
    registry = ProviderRegistry(temp_db_path)

    request = CreateProviderRequest(
        provider_id="update-target",
        provider_type=ProviderType.anthropic_compatible,
        base_url="http://localhost:8000",
        auth_strategy=AuthStrategy.none,
    )
    await registry.create_provider(request)

    update = UpdateProviderRequest(
        base_url="https://api.anthropic.com",
        priority=20,
        enabled=False,
    )

    updated = await registry.update_provider("update-target", update)
    assert updated is not None
    assert updated.base_url == "https://api.anthropic.com"
    assert updated.priority == 20
    assert updated.enabled is False
    assert updated.updated_at > updated.created_at

    # Test update non-existent provider raises error
    with pytest.raises(ProviderNotFoundError):
        await registry.update_provider("invalid-id", update)


@pytest.mark.asyncio
async def test_delete_provider(temp_db_path):
    """Test deleting an existing provider configuration."""
    registry = ProviderRegistry(temp_db_path)

    request = CreateProviderRequest(
        provider_id="delete-target",
        provider_type=ProviderType.local_gateway,
        base_url="http://localhost:8000",
        auth_strategy=AuthStrategy.none,
    )
    await registry.create_provider(request)

    res = await registry.delete_provider("delete-target")
    assert res is True

    # Get should return None
    assert await registry.get_provider("delete-target") is None

    # Test delete non-existent raises error
    with pytest.raises(ProviderNotFoundError):
        await registry.delete_provider("invalid-id")
