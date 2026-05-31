"""Test cases for the VexGateway HTTP endpoints.

Verifies routes for /health, /providers, /route, and /usage.
"""

import asyncio
import os
import tempfile
import pytest
from fastapi.testclient import TestClient

from vexgateway.config import get_settings
from vexgateway.db import init_db
from vexgateway.main import app


@pytest.fixture
def test_client():
    """Provides a TestClient with a fresh temporary database path configured."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)

    os.environ["VEXGATEWAY_DB_PATH"] = path
    get_settings.cache_clear()

    asyncio.run(init_db(path))

    with TestClient(app) as client:
        yield client

    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass
    del os.environ["VEXGATEWAY_DB_PATH"]
    get_settings.cache_clear()


def test_root_endpoint(test_client):
    """Test that GET / returns the main service definition."""
    response = test_client.get("/")
    assert response.status_code == 200
    json_data = response.json()
    assert json_data["service"] == "vexgateway"
    assert "version" in json_data


def test_providers_lifecycle(test_client):
    """Test the full HTTP REST lifecycle of provider configurations."""
    # 1. Create a provider (POST)
    payload = {
        "provider_id": "api-openai",
        "provider_type": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "auth_strategy": "bearer",
        "api_key_ref": "OPENAI_API_KEY",
        "priority": 25,
        "capabilities": ["chat", "embeddings"],
    }
    response = test_client.post("/providers", json=payload)
    assert response.status_code == 201
    created_data = response.json()
    assert created_data["provider_id"] == "api-openai"
    assert created_data["timeout_seconds"] == 30  # Falls back to settings
    assert created_data["max_retries"] == 1  # Falls back to settings

    # 2. Duplicate registration protection (POST Conflict)
    response = test_client.post("/providers", json=payload)
    assert response.status_code == 409

    # 3. Retrieve a single provider (GET)
    response = test_client.get("/providers/api-openai")
    assert response.status_code == 200
    get_data = response.json()
    assert get_data["provider_id"] == "api-openai"
    assert get_data["priority"] == 25

    # 4. GET 404 on missing provider
    response = test_client.get("/providers/non-existent-id")
    assert response.status_code == 404

    # 5. List providers (GET)
    response = test_client.get("/providers")
    assert response.status_code == 200
    providers_list = response.json()
    assert len(providers_list) == 1
    assert providers_list[0]["provider_id"] == "api-openai"

    # 6. Update provider configurations (PATCH)
    patch_payload = {
        "base_url": "https://new-endpoint.openai.com/v1",
        "priority": 5,
        "enabled": False,
    }
    response = test_client.patch("/providers/api-openai", json=patch_payload)
    assert response.status_code == 200
    patched_data = response.json()
    assert patched_data["base_url"] == "https://new-endpoint.openai.com/v1"
    assert patched_data["priority"] == 5
    assert patched_data["enabled"] is False

    # PATCH missing returns 404
    response = test_client.patch("/providers/non-existent-id", json=patch_payload)
    assert response.status_code == 404

    # 7. Delete provider configurations (DELETE)
    response = test_client.delete("/providers/api-openai")
    assert response.status_code == 204

    # Verify deleted
    response = test_client.get("/providers/api-openai")
    assert response.status_code == 404

    # DELETE missing returns 404
    response = test_client.delete("/providers/api-openai")
    assert response.status_code == 404
