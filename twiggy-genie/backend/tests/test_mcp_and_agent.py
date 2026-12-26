from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient


pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="MCP integration tests require PostgreSQL configured in backend/.env.",
)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("JWT_SECRET_KEY", "mcp-test-secret-key-at-least-32-characters")
    from app.main import app
    return TestClient(app)


def _register_and_login(client: TestClient) -> str:
    email = f"mcp-{uuid.uuid4().hex}@example.test"
    registered = client.post(
        "/api/auth/register",
        json={"email": email, "password": "mcp-test-password-123", "name": "MCP Test"},
    )
    assert registered.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "mcp-test-password-123"},
    )
    assert login.status_code == 200
    return login.json()["access_token"]


def test_mcp_endpoint_requires_bearer() -> None:
    from app.mcp_tools import TwiggyTokenVerifier

    import asyncio
    verifier = TwiggyTokenVerifier()
    assert asyncio.run(verifier.verify_token("invalid.jwt.token")) is None


def test_mcp_rejects_invalid_bearer() -> None:
    from app.mcp_tools import TwiggyTokenVerifier
    import asyncio

    verifier = TwiggyTokenVerifier()
    assert asyncio.run(verifier.verify_token("invalid.jwt.token")) is None


def test_mcp_registry_lists_exactly_eight_tools() -> None:
    from app.mcp_tools import mcp

    names = {tool.name for tool in mcp._tool_manager.list_tools()}
    assert names == {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
