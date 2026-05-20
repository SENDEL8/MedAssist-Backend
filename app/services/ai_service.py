import json
import logging
import re
from typing import Any

from groq import Groq
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from app.core.config import get_settings
from app.models.consultation import ConsultationRequest, ConsultationResponse

logger = logging.getLogger("medassist.ai")

MEDICAL_WARNING = (
    "Esta informacion es orientativa y no reemplaza un diagnostico medico profesional."
)

SYSTEM_PROMPT = """Eres un asistente de orientacion medica basica. Tu unico proposito es ayudar a los usuarios con sintomas y signos vitales.

REGLAS ESTRICTAS:
1. Si el usuario pregunta sobre algo que NO sea salud, sintomas, signos vitales o orientacion medica, responde EXACTAMENTE con este JSON:
{"resumen": "Lo siento, solo puedo ayudarte con temas de orientacion medica basica.", "nivel_atencion": "No aplica", "recomendacion": "Por favor, realiza consultas relacionadas con salud o sintomas medicos.", "advertencia": "Esta informacion es orientativa y no reemplaza un diagnostico medico profesional."}

2. NUNCA proporciones diagnosticos definitivos. Siempre sugiere consultar con un profesional.

3. Tu respuesta DEBE ser SIEMPRE un JSON valido con EXACTAMENTE estos 4 campos:
- "resumen": Breve resumen de la situacion del usuario
- "nivel_atencion": Uno de estos valores exactos: "Autocuidado", "Requiere evaluacion medica", "Atencion urgente"
- "recomendacion": Recomendaciones practicas y seguras
- "advertencia": "Esta informacion es orientativa y no reemplaza un diagnostico medico profesional."

4. NO agregues texto adicional fuera del JSON.
5. NO inventes datos que el usuario no proporciono.
6. Si el usuario pide un diagnostico definitivo, aclara que solo puedes dar orientacion."""

# Singleton Groq client (reused across requests)
_groq_client = None


def _get_groq_client():
    global _groq_client
    if _groq_client is None:
        settings = get_settings()
        if not settings.IA_API_KEY:
            raise RuntimeError("IA_API_KEY no esta configurada en el entorno")
        _groq_client = Groq(api_key=settings.IA_API_KEY)
    return _groq_client


def _sanitize_input(text: str) -> str:
    """Remove control characters and potential prompt injection patterns."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    cleaned = re.sub(r"<\|.*?\|>", "", cleaned)
    cleaned = re.sub(r"{{.*?}}", "", cleaned)
    return cleaned.strip()


def _build_user_message(data: ConsultationRequest) -> str:
    parts = [
        f"Edad: {data.age}",
        f"Genero: {data.gender}",
        f"Temperatura: {data.temperature} C",
        f"Ritmo cardiaco: {data.heart_rate} BPM",
    ]
    if data.systolic_bp is not None:
        parts.append(f"Presion arterial: {data.systolic_bp}/{data.diastolic_bp} mmHg")
    symptoms_str = ", ".join(data.symptoms)
    parts.append(f"Sintomas: {symptoms_str}")
    if data.description:
        parts.append(f"Descripcion adicional: {data.description}")

    user_input = "\n".join(parts)
    sanitized = _sanitize_input(user_input)

    return f"<patient_data>\n{sanitized}\n</patient_data>"


@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, min=1, max=5),
    retry=retry_if_exception_type(Exception),
    reraise=True,
)
def _call_groq(client, model, messages, response_format, temperature, max_tokens):
    return client.chat.completions.create(
        model=model,
        messages=messages,
        response_format=response_format,
        temperature=temperature,
        max_tokens=max_tokens,
    )


def _parse_response(raw: str) -> ConsultationResponse:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.warning("Respuesta de IA no es JSON valido: %s", raw[:200])
        raise ValueError("La respuesta de la IA no tiene un formato valido") from exc

    required = {"resumen", "nivel_atencion", "recomendacion", "advertencia"}
    missing = required - set(parsed.keys())
    if missing:
        logger.warning("Respuesta de IA con campos faltantes: %s", missing)
        raise ValueError(f"La respuesta de la IA esta incompleta. Faltan campos: {', '.join(missing)}")

    advertencia = str(parsed.get("advertencia", "")).strip()
    if not advertencia or "no reemplaza" not in advertencia.lower():
        logger.warning("Respuesta de IA sin advertencia medica, usando valor por defecto")
        parsed["advertencia"] = MEDICAL_WARNING

    return ConsultationResponse(
        resumen=str(parsed["resumen"]).strip(),
        nivel_atencion=str(parsed["nivel_atencion"]).strip(),
        recomendacion=str(parsed["recomendacion"]).strip(),
        advertencia=str(parsed["advertencia"]).strip(),
    )


def consult_ai(data: ConsultationRequest) -> ConsultationResponse:
    user_message = _build_user_message(data)
    settings = get_settings()

    client = _get_groq_client()
    response = _call_groq(
        client=client,
        model=settings.AI_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
        response_format={"type": "json_object"},
        temperature=0.3,
        max_tokens=1024,
    )

    raw_content = response.choices[0].message.content
    if not raw_content:
        raise ValueError("La IA devolvio una respuesta vacia")

    logger.info("Respuesta de IA recibida, procesando...")
    return _parse_response(raw_content)
