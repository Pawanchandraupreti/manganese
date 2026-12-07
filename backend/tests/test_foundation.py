from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from fastapi import HTTPException

from app.auth.dependencies import require_admin
from app.main import app
from app.models import User


@pytest.fixture(autouse=True)
def isolated_database_path(tmp_path, monkeypatch):
    """Use a temporary working directory for the relative SQLite test URL."""
    monkeypatch.chdir(tmp_path)


def test_health_endpoint_reports_database():
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_registration_login_and_protected_profile():
    with TestClient(app) as client:
        email = f"{uuid4().hex}@example.com"
        registered = client.post(
            "/api/v1/auth/register",
            json={"email": email, "name": "Test User", "password": "secure-pass-123"},
        )
        assert registered.status_code == 201
        assert registered.json()["email"] == email

        login = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "secure-pass-123"},
        )
        assert login.status_code == 200
        token = login.json()["access_token"]

        profile = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert profile.status_code == 200
        assert profile.json()["id"] == registered.json()["id"]
        assert client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_invalid_credentials_and_protected_endpoint_reject():
    with TestClient(app) as client:
        email = f"{uuid4().hex}@example.com"
        client.post(
            "/api/v1/auth/register",
            json={"email": email, "name": "Test User", "password": "secure-pass-123"},
        )
        login = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "incorrect-password"},
        )
        assert login.status_code == 401
        profile = client.get("/api/v1/auth/me")
        assert profile.status_code == 403
        invalid_token = client.get(
            "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-valid-token"}
        )
        assert invalid_token.status_code == 401


def test_admin_authorization_dependency():
    administrator = User(id="admin-id", email="admin@example.com", name="Admin", password_hash="hash", role="admin")
    regular_user = User(id="user-id", email="user@example.com", name="User", password_hash="hash", role="user")
    assert require_admin(administrator) is administrator
    with pytest.raises(HTTPException) as error:
        require_admin(regular_user)
    assert error.value.status_code == 403


def test_duplicate_registration_and_invalid_payload():
    with TestClient(app) as client:
        email = f"{uuid4().hex}@example.com"
        payload = {"email": email, "name": "Test User", "password": "secure-pass-123"}
        assert client.post("/api/v1/auth/register", json=payload).status_code == 201
        assert client.post("/api/v1/auth/register", json=payload).status_code == 409
        assert client.post(
            "/api/v1/auth/register",
            json={"email": "invalid", "name": "x", "password": "short"},
        ).status_code == 422
