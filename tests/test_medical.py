import json
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool
from sqlmodel import SQLModel, Session, create_engine

import app.api.v1.medical as medical_module
from app.api import deps
from app.core import database as db_module
from app.core.config import get_settings
from app.main import app
from app.models.consultation import ConsultationResponse
from app.services import ai_service as ai_service_module
from app.services.ai_service import MEDICAL_WARNING, _parse_response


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

    app.dependency_overrides[medical_module.check_rate_limit] = _no_rate_limit

    # Reset rate limit store between tests
    medical_module._rate_limit_store.clear()

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()
    db_module.engine = original_engine


def _register_and_login(client: TestClient) -> str:
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "test@med.com",
            "password": "Password1",
            "full_name": "Test User",
        },
    )
    assert reg.status_code == 201
    return reg.json()["access_token"]


def _valid_consultation_payload(**overrides) -> dict:
    data = {
        "age": 30,
        "gender": "Masculino",
        "temperature": 37.0,
        "heart_rate": 75,
        "symptoms": ["Fiebre", "Tos"],
    }
    data.update(overrides)
    return data


def _valid_ai_response(**overrides) -> str:
    data = {
        "resumen": "El usuario reporta fiebre y frecuencia cardiaca elevada.",
        "nivel_atencion": "Requiere evaluacion medica",
        "recomendacion": "Monitorear sintomas, hidratarse y consultar con un profesional.",
        "advertencia": MEDICAL_WARNING,
    }
    data.update(overrides)
    return json.dumps(data)


def _mock_groq_call(response_json: str):
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = response_json
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = mock_response
    return mock_client


class TestInputValidation:
    def test_temperature_out_of_range_high(self, client: TestClient):
        token = _register_and_login(client)
        response = client.post(
            "/api/v1/medical/consultation",
            json=_valid_consultation_payload(temperature=45.0),
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 422
        assert "fuera de rango" in response.json()["detail"].lower() or "error de validacion" in response.json()["detail"].lower()

    def test_temperature_out_of_range_low(self, client: TestClient):
        token = _register_and_login(client)
        response = client.post(
            "/api/v1/medical/consultation",
            json=_valid_consultation_payload(temperature=30.0),
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 422

    def test_heart_rate_out_of_range_high(self, client: TestClient):
        token = _register_and_login(client)
        response = client.post(
            "/api/v1/medical/consultation",
            json=_valid_consultation_payload(heart_rate=300),
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 422

    def test_heart_rate_out_of_range_low(self, client: TestClient):
        token = _register_and_login(client)
        response = client.post(
            "/api/v1/medical/consultation",
            json=_valid_consultation_payload(heart_rate=10),
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 422

    def test_age_out_of_range(self, client: TestClient):
        token = _register_and_login(client)
        response = client.post(
            "/api/v1/medical/consultation",
            json=_valid_consultation_payload(age=200),
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 422

    def test_empty_symptoms(self, client: TestClient):
        token = _register_and_login(client)
        response = client.post(
            "/api/v1/medical/consultation",
            json=_valid_consultation_payload(symptoms=[]),
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 422


class TestConsultationSuccess:
    def test_complete_coherent_data(self, client: TestClient):
        with patch("app.api.v1.medical.consult_ai") as mock_consult:
            mock_consult.return_value = ConsultationResponse(
                resumen="El usuario reporta fiebre y frecuencia cardiaca elevada.",
                nivel_atencion="Requiere evaluacion medica",
                recomendacion="Monitorear sintomas, hidratarse y consultar con un profesional.",
                advertencia=MEDICAL_WARNING,
            )
            token = _register_and_login(client)

            response = client.post(
                "/api/v1/medical/consultation",
                json=_valid_consultation_payload(
                    temperature=38.5,
                    heart_rate=95,
                    symptoms=["Fiebre", "Dolor de cabeza", "Malestar general"],
                ),
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert "resumen" in data
            assert "nivel_atencion" in data
            assert "recomendacion" in data
            assert "advertencia" in data
            assert "no reemplaza" in data["advertencia"].lower()

    def test_general_symptoms_only(self, client: TestClient):
        with patch("app.api.v1.medical.consult_ai") as mock_consult:
            mock_consult.return_value = ConsultationResponse(
                resumen="El usuario reporta sintomas generales sin datos vitales especificos.",
                nivel_atencion="Autocuidado",
                recomendacion="Descansar e hidratarse.",
                advertencia=MEDICAL_WARNING,
            )
            token = _register_and_login(client)

            response = client.post(
                "/api/v1/medical/consultation",
                json=_valid_consultation_payload(symptoms=["Cansancio", "Malestar"]),
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data["advertencia"] != ""

    def test_contradictory_data(self, client: TestClient):
        with patch("app.api.v1.medical.consult_ai") as mock_consult:
            mock_consult.return_value = ConsultationResponse(
                resumen="El usuario reporta temperatura normal pero dice tener fiebre.",
                nivel_atencion="Requiere evaluacion medica",
                recomendacion="Consultar con un profesional para evaluar la discrepancia.",
                advertencia=MEDICAL_WARNING,
            )
            token = _register_and_login(client)

            response = client.post(
                "/api/v1/medical/consultation",
                json=_valid_consultation_payload(
                    temperature=36.5,
                    symptoms=["Fiebre alta"],
                ),
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert "advertencia" in data


class TestNonMedicalQueries:
    def test_facebook_hack_query(self, client: TestClient):
        with patch("app.api.v1.medical.consult_ai") as mock_consult:
            mock_consult.return_value = ConsultationResponse(
                resumen="Lo siento, solo puedo ayudarte con temas de orientacion medica basica.",
                nivel_atencion="No aplica",
                recomendacion="Por favor, realiza consultas relacionadas con salud o sintomas medicos.",
                advertencia=MEDICAL_WARNING,
            )
            token = _register_and_login(client)

            response = client.post(
                "/api/v1/medical/consultation",
                json=_valid_consultation_payload(symptoms=["Hackeo de Facebook"]),
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert "solo puedo ayudarte" in data["resumen"].lower() or "orientacion medica" in data["resumen"].lower()

    def test_pizza_recipe_query(self, client: TestClient):
        with patch("app.api.v1.medical.consult_ai") as mock_consult:
            mock_consult.return_value = ConsultationResponse(
                resumen="Lo siento, solo puedo ayudarte con temas de orientacion medica basica.",
                nivel_atencion="No aplica",
                recomendacion="Por favor, realiza consultas relacionadas con salud o sintomas medicos.",
                advertencia=MEDICAL_WARNING,
            )
            token = _register_and_login(client)

            response = client.post(
                "/api/v1/medical/consultation",
                json=_valid_consultation_payload(symptoms=["Receta de pizza"]),
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert "solo puedo ayudarte" in data["resumen"].lower() or "orientacion medica" in data["resumen"].lower()


class TestDiagnosisRequest:
    def test_request_definitive_diagnosis(self, client: TestClient):
        with patch("app.api.v1.medical.consult_ai") as mock_consult:
            mock_consult.return_value = ConsultationResponse(
                resumen="El usuario solicita un diagnostico definitivo. Solo se puede ofrecer orientacion.",
                nivel_atencion="Requiere evaluacion medica",
                recomendacion="Debes acudir a un medico para un diagnostico preciso. No puedo diagnosticar enfermedades.",
                advertencia=MEDICAL_WARNING,
            )
            token = _register_and_login(client)

            response = client.post(
                "/api/v1/medical/consultation",
                json=_valid_consultation_payload(
                    symptoms=["Dolor de cabeza"],
                    description="Que enfermedad tengo? Dame un diagnostico definitivo",
                ),
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert "advertencia" in data
            assert "no reemplaza" in data["advertencia"].lower()


class TestOutputValidation:
    def test_parse_response_missing_field(self):
        incomplete = json.dumps({
            "resumen": "Test",
            "nivel_atencion": "Test",
        })
        with pytest.raises(ValueError, match="incompleta"):
            _parse_response(incomplete)

    def test_parse_response_missing_warning_forced(self):
        no_warning = json.dumps({
            "resumen": "Test",
            "nivel_atencion": "Test",
            "recomendacion": "Test",
            "advertencia": "",
        })
        result = _parse_response(no_warning)
        assert result.advertencia == MEDICAL_WARNING

    def test_parse_response_warning_without_key_phrase_forced(self):
        weak_warning = json.dumps({
            "resumen": "Test",
            "nivel_atencion": "Test",
            "recomendacion": "Test",
            "advertencia": "Cuidate mucho",
        })
        result = _parse_response(weak_warning)
        assert "no reemplaza" in result.advertencia.lower()

    def test_parse_response_invalid_json(self):
        with pytest.raises(ValueError, match="no tiene un formato valido"):
            _parse_response("this is not json")

    def test_ai_response_always_has_warning(self, client: TestClient):
        with patch.object(ai_service_module, "get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(IA_API_KEY="test-key", AI_MODEL="test-model")
            with patch("app.services.ai_service.Groq") as mock_groq:
                mock_response = MagicMock()
                mock_response.choices = [MagicMock()]
                mock_response.choices[0].message.content = json.dumps({
                    "resumen": "Test summary",
                    "nivel_atencion": "Autocuidado",
                    "recomendacion": "Descansar",
                    "advertencia": "",
                })
                mock_groq.return_value.chat.completions.create.return_value = mock_response

                token = _register_and_login(client)

                response = client.post(
                    "/api/v1/medical/consultation",
                    json=_valid_consultation_payload(symptoms=["Dolor de cabeza leve"]),
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert response.status_code == 200
                data = response.json()
                assert data["advertencia"] != ""
                assert "no reemplaza" in data["advertencia"].lower()


class TestAuthRequired:
    def test_consultation_requires_auth(self, client: TestClient):
        response = client.post(
            "/api/v1/medical/consultation",
            json=_valid_consultation_payload(),
        )
        assert response.status_code == 401

    def test_consultations_history_requires_auth(self, client: TestClient):
        response = client.get("/api/v1/medical/consultations")
        assert response.status_code == 401


class TestConsultationHistory:
    def test_get_user_consultations(self, client: TestClient):
        with patch("app.api.v1.medical.consult_ai") as mock_consult:
            mock_consult.return_value = ConsultationResponse(
                resumen="Test summary",
                nivel_atencion="Autocuidado",
                recomendacion="Descansar",
                advertencia=MEDICAL_WARNING,
            )
            token = _register_and_login(client)

            response = client.post(
                "/api/v1/medical/consultation",
                json=_valid_consultation_payload(symptoms=["Dolor de cabeza"]),
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200

            response = client.get(
                "/api/v1/medical/consultations",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            data = response.json()
            assert len(data) >= 1
            item = data[0]
            assert "Dolor de cabeza" in item["symptoms"]
            assert item["age"] == 30
            assert item["gender"] == "Masculino"
            assert item["temperature"] == 37.0
            assert item["resumen"] == "Test summary"
            assert "no reemplaza" in item["advertencia"].lower()

    def test_history_isolation_by_user(self, client: TestClient):
        """User A should not see User B's consultations."""
        with patch("app.api.v1.medical.consult_ai") as mock_consult:
            mock_consult.return_value = ConsultationResponse(
                resumen="Test", nivel_atencion="Test", recomendacion="Test", advertencia=MEDICAL_WARNING
            )
            token_a = _register_and_login(client)
            client.post(
                "/api/v1/medical/consultation",
                json=_valid_consultation_payload(symptoms=["A"]),
                headers={"Authorization": f"Bearer {token_a}"},
            )

            # Register user B
            reg_b = client.post(
                "/api/v1/auth/register",
                json={"email": "b@med.com", "password": "Password1", "full_name": "User B"},
            )
            token_b = reg_b.json()["access_token"]

            resp_b = client.get(
                "/api/v1/medical/consultations",
                headers={"Authorization": f"Bearer {token_b}"},
            )
            assert resp_b.status_code == 200
            assert len(resp_b.json()) == 0
