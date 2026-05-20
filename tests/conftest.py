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
    """Clear cached settings between tests to ensure isolation."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(name="client")
def client_fixture():
    """Create a test client with an in-memory SQLite database."""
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

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()
    db_module.engine = original_engine
