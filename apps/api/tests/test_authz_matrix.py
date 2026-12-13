"""Every write endpoint rejects anonymous and viewer accounts.

The route table is read from the generated OpenAPI schema so a new write
endpoint without a guard fails this test instead of shipping silently.
"""

from __future__ import annotations

import re
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.helpers import login, login_as

VIEWER_PASSWORD = "viewer-pass-123"
WRITE_METHODS = {"post", "put", "patch", "delete"}
# Session endpoints are about establishing/clearing the cookie, not writes.
AUTH_PATHS = {"/api/v1/auth/login", "/api/v1/auth/logout"}


def _write_operations(client: TestClient) -> list[tuple[str, str]]:
    app = cast(FastAPI, client.app)
    operations: list[tuple[str, str]] = []
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if method in WRITE_METHODS and path not in AUTH_PATHS:
                operations.append((method.upper(), re.sub(r"\{[^}]+\}", "1", path)))
    return operations


@pytest.fixture()
def viewer_client(client: TestClient) -> TestClient:
    login(client)
    created = client.post(
        "/api/v1/users",
        json={"username": "viewer", "password": VIEWER_PASSWORD, "role": "viewer"},
    )
    assert created.status_code == 201, created.text
    login_as(client, "viewer", VIEWER_PASSWORD)
    return client


def test_every_write_endpoint_requires_a_session(client: TestClient) -> None:
    operations = _write_operations(client)
    assert operations
    client.cookies.clear()

    for method, path in operations:
        response = client.request(method, path, json={})
        assert response.status_code == 401, f"{method} {path} -> {response.status_code}"
        assert response.json()["error"]["code"] == "unauthorized"


def test_every_write_endpoint_rejects_viewers(viewer_client: TestClient) -> None:
    for method, path in _write_operations(viewer_client):
        response = viewer_client.request(method, path, json={})
        assert response.status_code == 403, f"{method} {path} -> {response.status_code}"
        assert response.json()["error"]["code"] == "forbidden"
