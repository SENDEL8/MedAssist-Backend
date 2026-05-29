import json
import logging
import re
from typing import Any

from groq import Groq
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from app.core.config import get_settings
from app.models.consultation import ConsultationRequest, ConsultationResponse

logger = logging.getLogger("medassist.ai")

# Disclaimer que la app muestra por su cuenta — se mantiene como constante
# para compatibilidad con tests existentes.
MEDICAL_WARNING = (
    "Esta orientacion no reemplaza una consulta medica presencial. "
    "Siempre consulta con un profesional de la salud."
)

SYSTEM_PROMPT = """Eres un asistente de orientacion medica basica. Tu unico proposito es ayudar a los usuarios con sintomas y signos vitales.

REGLAS ESTRICTAS:

1. Responde SIEMPRE en formato JSON con EXACTAMENTE estos 3 campos:
   - "resumen": texto breve
   - "nivel_atencion": "Autocuidado" | "Requiere evaluacion medica" | "Atencion urgente" | "No aplica"
   - "recomendacion": texto

2. Si el usuario pregunta sobre temas NO medicos (comida, tecnologia, deportes, etc):
   {"resumen": "Lo siento, solo puedo ayudarte con temas de orientacion medica basica.", "nivel_atencion": "No aplica", "recomendacion": "Por favor, realiza consultas relacionadas con salud o sintomas medicos."}

3. Evalua la COHERENCIA MEDICA BIOLOGICA de los sintomas y la descripcion. Rechaza como incoherente cuando:
   a) El tejido NO puede producir ese sintoma biologicamente (ej: pelo y uñas son queratina sin nervios; "me duele el pelo" es biologicamente imposible)
   b) El sintoma se atribuye a algo que NO es parte del cuerpo humano (ej: "me duele la sombra", "dolor en la radiografia")
   c) Describe un evento fisicamente imposible sin causa externa (ej: "se me cayo el ojo solo")
   d) Es una metafora, chiste o situacion absurda sin correlato medico real
   Si la descripcion NO es medicamente coherente:
   {"resumen": "La descripcion proporcionada no corresponde a un sintoma medicamente posible.", "nivel_atencion": "No aplica", "recomendacion": "Por favor, describe tus sintomas o molestias reales para poder orientarte."}

4. NUNCA proporciones diagnosticos definitivos.

5. NO inventes datos que el usuario no proporciono.

6. NO agregues texto adicional fuera del JSON.

7. berifica que no hayan valosres contradictorios o incoherentes entre los sintomas y signos vitales por ejemlo que tenga fiebre pero que su temperatura se normal. Si hay incoherencias, responde con el mismo mensaje de rechazo del punto 3."""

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


# Patterns that indicate a medically nonsensical description.
# These match BEFORE calling the AI to save tokens on obvious nonsense.
_NONSENSE_DESCRIPTION_PATTERNS: list[re.Pattern] = [
    # Pain attributed to non-innervated tissues (hair, nails as tissue)
    re.compile(r'\b(duele|dolor|molestia|ardor|quemaz[oó]n|picaz[oó]n)\b.*\b(pelo|cabello)\b', re.IGNORECASE),
    re.compile(r'\b(pelo|cabello)\b.*\b(duele|dolor|molestia|ardor|quemaz[oó]n|picaz[oó]n)\b', re.IGNORECASE),
    # Symptoms attributed to non-body objects or abstract concepts
    re.compile(r'\b(duele|dolor)\b.*\b(sombra|reflejo|aura|esp[íi]ritu|fantasma|sue[ñn]o|radiograf[íi]a|foto|imagen|silla|mesa|cama|techo|pared|piso|computadora|celular|televisi[óo]n)\b', re.IGNORECASE),
    # Impossible spontaneous bodily events (body part detaching/breaking without trauma)
    re.compile(r'\bse\s+(me\s+)?(cay[oó]|callo|rompi[oó]|quem[oó]|desprendi[oó])\b.*\b(ojo|brazo|pierna|dedo|mano|pie|cabeza|nariz|oreja)\b', re.IGNORECASE),
]


def _validate_description_coherence(data: ConsultationRequest) -> ConsultationResponse | None:
    """Pre-validate that the additional description has medical coherence.

    Returns a rejection ConsultationResponse if the description matches
    known nonsense patterns, or None if the description passes the check.
    """
    if not data.description:
        return None

    for pattern in _NONSENSE_DESCRIPTION_PATTERNS:
        if pattern.search(data.description):
            logger.info(
                "Descripcion sin coherencia medica (pre-validacion): %s",
                data.description[:120],
            )
            return ConsultationResponse(
                resumen="La descripcion proporcionada no corresponde a un sintoma medicamente posible.",
                nivel_atencion="No aplica",
                recomendacion="Por favor, describe tus sintomas o molestias reales para poder orientarte.",
            )

    return None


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

    required = {"resumen", "nivel_atencion", "recomendacion"}
    missing = required - set(parsed.keys())
    if missing:
        logger.warning("Respuesta de IA con campos faltantes: %s", missing)
        raise ValueError(f"La respuesta de la IA esta incompleta. Faltan campos: {', '.join(missing)}")

    return ConsultationResponse(
        resumen=str(parsed["resumen"]).strip(),
        nivel_atencion=str(parsed["nivel_atencion"]).strip(),
        recomendacion=str(parsed["recomendacion"]).strip(),
    )


def consult_ai(data: ConsultationRequest) -> ConsultationResponse:
    rejection = _validate_description_coherence(data)
    if rejection:
        return rejection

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
