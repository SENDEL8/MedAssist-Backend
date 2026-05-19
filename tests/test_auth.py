import pytest
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool
from sqlmodel import SQLModel, Session, create_engine

from app.api import deps
from app.core import database as db_module
from app.core.config import get_settings
from app.main import app


@pytest.fixture(autouse=True)
def clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(name="client")
def client_fixture():
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(test_engine)

    original_engine = db_module.engine

    def get_test_session():
        with Session(test_engine) as session:
            yield session

    db_module.engine = test_engine
    app.dependency_overrides[db_module.get_session] = get_test_session
    app.dependency_overrides[deps.get_session] = get_test_session

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()
    db_module.engine = original_engine


VALID_USER = {
    "email": "test@example.com",
    "password": "Password1",
    "full_name": "Test User",
}


class TestRegister:
    def test_register_success(self, client: TestClient):
        response = client.post("/api/v1/auth/register", json=VALID_USER)
        assert response.status_code == 201
        data = response.json()
        assert "access_token" in data
        assert data["user"]["email"] == "test@example.com"
        assert data["user"]["full_name"] == "Test User"

    def test_register_duplicate_email(self, client: TestClient):
        client.post("/api/v1/auth/register", json=VALID_USER)
        response = client.post("/api/v1/auth/register", json=VALID_USER)
        assert response.status_code == 409
        assert "ya existe" in response.json()["detail"].lower()

    def test_register_invalid_email(self, client: TestClient):
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "not-an-email", "password": "Password1", "full_name": "Test"},
        )
        assert response.status_code == 422

    def test_register_weak_password(self, client: TestClient):
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "weak@example.com", "password": "short", "full_name": "Test"},
        )
        assert response.status_code == 422

    def test_register_password_no_uppercase(self, client: TestClient):
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "test2@example.com", "password": "password1", "full_name": "Test"},
        )
        assert response.status_code == 422

    def test_register_password_no_lowercase(self, client: TestClient):
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "test3@example.com", "password": "PASSWORD1", "full_name": "Test"},
        )
        assert response.status_code == 422

    def test_register_password_no_digit(self, client: TestClient):
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "test4@example.com", "password": "Passwordx", "full_name": "Test"},
        )
        assert response.status_code == 422


class TestLogin:
    def test_login_success(self, client: TestClient):
        client.post("/api/v1/auth/register", json=VALID_USER)
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "test@example.com", "password": "Password1"},
        )
        assert response.status_code == 200
        assert "access_token" in response.json()

    def test_login_wrong_password(self, client: TestClient):
        client.post("/api/v1/auth/register", json=VALID_USER)
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "test@example.com", "password": "WrongPass1"},
        )
        assert response.status_code == 401

    def test_login_nonexistent_user(self, client: TestClient):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "Password1"},
        )
        assert response.status_code == 401

    def test_login_case_insensitive_email(self, client: TestClient):
        client.post("/api/v1/auth/register", json=VALID_USER)
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "TEST@EXAMPLE.COM", "password": "Password1"},
        )
        assert response.status_code == 200


class TestGetMe:
    def test_get_me_authenticated(self, client: TestClient):
        reg = client.post("/api/v1/auth/register", json=VALID_USER)
        token = reg.json()["access_token"]
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200
        assert response.json()["email"] == "test@example.com"

    def test_get_me_unauthenticated(self, client: TestClient):
        response = client.get("/api/v1/auth/me")
        assert response.status_code == 401

    def test_get_me_invalid_token(self, client: TestClient):
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer invalidtoken123"},
        )
        assert response.status_code == 401
