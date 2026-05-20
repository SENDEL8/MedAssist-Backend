import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

import app.api.v1.labs as labs_module
import app.api.v1.medical as medical_module
from app.core import rate_limiter as rate_limiter_module
from app.core.database import engine
from app.main import app


@pytest.fixture(name="base_client")
def base_client_fixture():
    SQLModel.metadata.create_all(engine)
    try:
        yield TestClient(app)
    finally:
        SQLModel.metadata.drop_all(engine)


@pytest.fixture(name="client")
def client_fixture(base_client: TestClient):
    def _no_rate_limit():
        pass

    app.dependency_overrides[labs_module.check_vision_rate_limit] = _no_rate_limit
    app.dependency_overrides[medical_module.check_consultation_rate_limit] = _no_rate_limit
    rate_limiter_module._in_memory_store.clear()

    yield base_client

    app.dependency_overrides.pop(labs_module.check_vision_rate_limit, None)
    app.dependency_overrides.pop(medical_module.check_consultation_rate_limit, None)
    rate_limiter_module._in_memory_store.clear()
