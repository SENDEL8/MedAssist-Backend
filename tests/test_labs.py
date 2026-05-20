import json
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool
from sqlmodel import SQLModel, Session, create_engine

import app.api.v1.labs as labs_module
from app.api import deps
from app.core import database as db_module
from app.core.config import get_settings
from app.main import app
from app.models.lab_exam import LabExamResponse
from app.services.vision_service import MEDICAL_WARNING, _parse_response, VisionError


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

    def _no_rate_limit():
        pass

    app.dependency_overrides[labs_module.check_vision_rate_limit] = _no_rate_limit

    labs_module._vision_rate_limit_store.clear()

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()
    db_module.engine = original_engine


def _register_and_login(client: TestClient, email: str = "test@med.com") -> str:
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Password1",
            "full_name": "Test User",
        },
    )
    assert reg.status_code == 201
    return reg.json()["access_token"]


def _valid_lab_exam_response(**overrides) -> str:
    data = {
        "extracted_values": [
            {
                "name": "Glucosa",
                "value": "120",
                "unit": "mg/dL",
                "reference_range": "70-100",
                "is_out_of_range": True,
            }
        ],
        "plain_language_summary": "Sus niveles de glucosa estan ligeramente elevados.",
        "medical_warning": MEDICAL_WARNING,
    }
    data.update(overrides)
    return json.dumps(data)


def _mock_gemini_call(response_json: str):
    mock_response = MagicMock()
    mock_response.text = response_json
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = mock_response
    return mock_client


# JPEG and PNG magic bytes for file validation tests
JPEG_HEADER = b"\xff\xd8\xff\xe0\x00\x10JFIF"
PNG_HEADER = b"\x89PNG\r\n\x1a\n"


class TestParseResponse:
    def test_valid_response_parsed_correctly(self):
        result = _parse_response(_valid_lab_exam_response())
        assert len(result.extracted_values) == 1
        assert result.extracted_values[0].name == "Glucosa"
        assert result.extracted_values[0].is_out_of_range is True
        assert "no reemplaza" in result.medical_warning.lower()

    def test_missing_fields_raises_error(self):
        incomplete = json.dumps({
            "extracted_values": [],
            "plain_language_summary": "Test",
        })
        with pytest.raises(VisionError, match="incompleta"):
            _parse_response(incomplete)

    def test_missing_warning_forced(self):
        no_warning = json.dumps({
            "extracted_values": [],
            "plain_language_summary": "Test",
            "medical_warning": "",
        })
        result = _parse_response(no_warning)
        assert result.medical_warning == MEDICAL_WARNING

    def test_warning_without_key_phrase_forced(self):
        weak_warning = json.dumps({
            "extracted_values": [],
            "plain_language_summary": "Test",
            "medical_warning": "Cuidate mucho",
        })
        result = _parse_response(weak_warning)
        assert "no reemplaza" in result.medical_warning.lower()

    def test_invalid_json_raises_error(self):
        with pytest.raises(VisionError, match="no tiene un formato valido"):
            _parse_response("this is not json")

    def test_error_response_from_model_raises(self):
        error_response = json.dumps({
            "error": "no_lab_exam",
            "message": "La imagen no parece ser un examen de laboratorio.",
        })
        with pytest.raises(VisionError) as exc_info:
            _parse_response(error_response)
        assert exc_info.value.error_type == "no_lab_exam"

    def test_unreadable_error_from_model_raises(self):
        error_response = json.dumps({
            "error": "unreadable",
            "message": "No se pudo leer el examen.",
        })
        with pytest.raises(VisionError) as exc_info:
            _parse_response(error_response)
        assert exc_info.value.error_type == "unreadable"


class TestLabExamSuccess:
    def test_analyze_lab_exam_success(self, client: TestClient):
        with patch("app.api.v1.labs.analyze_image") as mock_analyze:
            mock_analyze.return_value = LabExamResponse(
                extracted_values=[
                    {
                        "name": "Glucosa",
                        "value": "120",
                        "unit": "mg/dL",
                        "reference_range": "70-100",
                        "is_out_of_range": True,
                    }
                ],
                plain_language_summary="Sus niveles de glucosa estan ligeramente elevados.",
                medical_warning=MEDICAL_WARNING,
            )

            token = _register_and_login(client)

            response = client.post(
                "/api/v1/labs/analyze",
                files={"file": ("test.jpg", JPEG_HEADER + JPEG_HEADER + b"fake-image-data", "image/jpeg")},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert len(data["extracted_values"]) == 1
            assert data["extracted_values"][0]["name"] == "Glucosa"
            assert "no reemplaza" in data["medical_warning"].lower()

    def test_analyze_lab_exam_with_png(self, client: TestClient):
        with patch("app.api.v1.labs.analyze_image") as mock_analyze:
            mock_analyze.return_value = LabExamResponse(
                extracted_values=[],
                plain_language_summary="Examen normal.",
                medical_warning=MEDICAL_WARNING,
            )

            token = _register_and_login(client)

            response = client.post(
                "/api/v1/labs/analyze",
                files={"file": ("test.png", PNG_HEADER + JPEG_HEADER + b"fake-image-data", "image/png")},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200


class TestFileValidation:
    def test_reject_non_image_file(self, client: TestClient):
        token = _register_and_login(client)

        response = client.post(
            "/api/v1/labs/analyze",
            files={"file": ("test.pdf", b"fake-pdf-data", "application/pdf")},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 422
        assert "Formato no soportado" in response.json()["detail"]

    def test_reject_large_file(self, client: TestClient):
        token = _register_and_login(client)

        large_data = b"x" * (11 * 1024 * 1024)  # 11MB

        response = client.post(
            "/api/v1/labs/analyze",
            files={"file": ("large.jpg", large_data, "image/jpeg")},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 422
        assert "demasiado grande" in response.json()["detail"]


class TestVisionErrors:
    def test_non_lab_exam_image(self, client: TestClient):
        with patch("app.api.v1.labs.analyze_image") as mock_analyze:
            mock_analyze.side_effect = VisionError(
                "La imagen no parece ser un examen de laboratorio.",
                "no_lab_exam",
            )

            token = _register_and_login(client)

            response = client.post(
                "/api/v1/labs/analyze",
                files={"file": ("selfie.jpg", JPEG_HEADER + JPEG_HEADER + b"fake-image-data", "image/jpeg")},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 422
            assert "no parece ser un examen" in response.json()["detail"]

    def test_unreadable_image(self, client: TestClient):
        with patch("app.api.v1.labs.analyze_image") as mock_analyze:
            mock_analyze.side_effect = VisionError(
                "No se pudo leer el examen. Intente tomar una foto mas clara.",
                "unreadable",
            )

            token = _register_and_login(client)

            response = client.post(
                "/api/v1/labs/analyze",
                files={"file": ("blurry.jpg", JPEG_HEADER + JPEG_HEADER + b"fake-image-data", "image/jpeg")},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 422

    def test_api_error_returns_502(self, client: TestClient):
        with patch("app.api.v1.labs.analyze_image") as mock_analyze:
            mock_analyze.side_effect = VisionError(
                "Error al procesar la imagen con IA.",
                "api_error",
            )

            token = _register_and_login(client)

            response = client.post(
                "/api/v1/labs/analyze",
                files={"file": ("test.jpg", JPEG_HEADER + b"fake-image-data", "image/jpeg")},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 502

    def test_missing_gemini_api_key_returns_503(self, client: TestClient):
        with patch("app.api.v1.labs.analyze_image") as mock_analyze:
            mock_analyze.side_effect = RuntimeError("GEMINI_API_KEY no esta configurada")

            token = _register_and_login(client)

            response = client.post(
                "/api/v1/labs/analyze",
                files={"file": ("test.jpg", JPEG_HEADER + b"fake-image-data", "image/jpeg")},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 503


class TestAuthRequired:
    def test_analyze_requires_auth(self, client: TestClient):
        response = client.post(
            "/api/v1/labs/analyze",
            files={"file": ("test.jpg", JPEG_HEADER + b"fake-image-data", "image/jpeg")},
        )
        assert response.status_code == 401

    def test_history_requires_auth(self, client: TestClient):
        response = client.get("/api/v1/labs/history")
        assert response.status_code == 401


class TestLabExamHistory:
    def test_get_user_lab_exams(self, client: TestClient):
        with patch("app.api.v1.labs.analyze_image") as mock_analyze:
            mock_analyze.return_value = LabExamResponse(
                extracted_values=[
                    {
                        "name": "Glucosa",
                        "value": "120",
                        "unit": "mg/dL",
                        "reference_range": "70-100",
                        "is_out_of_range": True,
                    }
                ],
                plain_language_summary="Glucosa elevada.",
                medical_warning=MEDICAL_WARNING,
            )

            token = _register_and_login(client)

            response = client.post(
                "/api/v1/labs/analyze",
                files={"file": ("test.jpg", JPEG_HEADER + b"fake-image-data", "image/jpeg")},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200

            response = client.get(
                "/api/v1/labs/history",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert len(data) >= 1
            item = data[0]
            assert item["plain_language_summary"] == "Glucosa elevada."
            assert len(item["extracted_values"]) == 1
            assert item["extracted_values"][0]["name"] == "Glucosa"

    def test_history_isolation_by_user(self, client: TestClient):
        """User A should not see User B's lab exams."""
        with patch("app.api.v1.labs.analyze_image") as mock_analyze:
            mock_analyze.return_value = LabExamResponse(
                extracted_values=[],
                plain_language_summary="Test",
                medical_warning=MEDICAL_WARNING,
            )

            token_a = _register_and_login(client, email="a@med.com")
            client.post(
                "/api/v1/labs/analyze",
                files={"file": ("test.jpg", JPEG_HEADER + b"fake-image-data", "image/jpeg")},
                headers={"Authorization": f"Bearer {token_a}"},
            )

            reg_b = client.post(
                "/api/v1/auth/register",
                json={"email": "b@med.com", "password": "Password1", "full_name": "User B"},
            )
            token_b = reg_b.json()["access_token"]

            resp_b = client.get(
                "/api/v1/labs/history",
                headers={"Authorization": f"Bearer {token_b}"},
            )
            assert resp_b.status_code == 200
            assert len(resp_b.json()) == 0


class TestRateLimiting:
    def test_rate_limit_triggers_after_max_calls(self, client: TestClient):
        """Rate limit should trigger after 3 requests (default VISION_RATE_LIMIT_CALLS)."""
        with patch("app.api.v1.labs.analyze_image") as mock_analyze:
            mock_analyze.return_value = LabExamResponse(
                extracted_values=[],
                plain_language_summary="Test",
                medical_warning=MEDICAL_WARNING,
            )

            token = _register_and_login(client)

            # Remove rate limit override for this test
            app.dependency_overrides.pop(labs_module.check_vision_rate_limit, None)
            labs_module._vision_rate_limit_store.clear()

            # First 3 requests should succeed
            for i in range(3):
                response = client.post(
                    "/api/v1/labs/analyze",
                    files={"file": (f"test{i}.jpg", JPEG_HEADER + b"fake-image-data", "image/jpeg")},
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert response.status_code == 200, f"Request {i+1} should succeed"

            # 4th request should be rate limited
            response = client.post(
                "/api/v1/labs/analyze",
                files={"file": ("test4.jpg", JPEG_HEADER + b"fake-image-data", "image/jpeg")},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 429
            assert "Demasiadas solicitudes" in response.json()["detail"]

            # Restore rate limit override for other tests
            def _no_rate_limit():
                pass
            app.dependency_overrides[labs_module.check_vision_rate_limit] = _no_rate_limit
