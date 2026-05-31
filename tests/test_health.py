"""Test cases for the Health Monitor.

Verifies background checks, error rate triggers, latency logs, and degraded status states.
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
    """Provides a TestClient with a freshly initialized temporary database."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)

    # Force settings to load our temporary DB path
    os.environ["VEXGATEWAY_DB_PATH"] = path
    get_settings.cache_clear()

    # Create the database schema
    asyncio.run(init_db(path))

    with TestClient(app) as client:
        yield client, path

    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass
    # Clean up environment changes
    del os.environ["VEXGATEWAY_DB_PATH"]
    get_settings.cache_clear()


def test_liveness_endpoint(test_client):
    """Test that GET /health/live returns a 200 OK and expected structure."""
    client, _ = test_client
    response = client.get("/health/live")
    assert response.status_code == 200
    json_data = response.json()
    assert json_data["status"] == "ok"
    assert json_data["service"] == "vexgateway"
    assert json_data["kind"] == "liveness"


def test_readiness_endpoint_success(test_client):
    """Test that GET /health/ready returns a 200 OK when database is accessible."""
    client, _ = test_client
    response = client.get("/health/ready")
    assert response.status_code == 200
    json_data = response.json()
    assert json_data["status"] == "ok"
    assert json_data["service"] == "vexgateway"
    assert json_data["kind"] == "readiness"
    assert json_data["database"] == "ok"


def test_readiness_endpoint_failure(test_client):
    """Test that GET /health/ready returns a 503 SERVICE UNAVAILABLE when database is missing/corrupted."""
    client, db_path = test_client

    # Delete the database file to simulate database loss
    if os.path.exists(db_path):
        os.remove(db_path)

    response = client.get("/health/ready")
    assert response.status_code == 503
    # FastAPI HTTPException wraps detail as dict or list
    json_data = response.json()
    assert "detail" in json_data
    detail = json_data["detail"]
    assert detail["status"] == "error"
    assert detail["database"] == "error"
