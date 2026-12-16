"""Shared pytest fixtures.

Requires TEST_DATABASE_URL (PostgreSQL) and MONGO_URI to point at reachable services
(``docker compose exec backend pytest`` sets them via compose.yaml).
"""

import os

import pytest

from app import create_app


@pytest.fixture
def app():
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.fail("TEST_DATABASE_URL must be set to run the backend test suite.")
    app = create_app("testing")
    yield app


@pytest.fixture
def client(app):
    return app.test_client()
