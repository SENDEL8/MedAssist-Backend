import json
import logging
from typing import Any

from google import genai
from google.genai import types

from app.core.config import get_settings
from app.models.lab_exam import ExtractedValue, LabExamResponse

logger = logging.getLogger("medassist.vision")

MEDICAL_WARNING = (
    "Esta informacion es orientativa y no reemplaza un diagnostico medico profesional."
)

SYSTEM_PROMPT = """Eres un asistente de analisis de examenes de laboratorio. Tu proposito es extraer valores de examenes de sangre y explicarlos en lenguaje sencillo.

REGLAS ESTRICTAS:
1. Si la imagen NO es un examen de laboratorio, responde EXACTAMENTE con este JSON:
{"error": "no_lab_exam", "message": "La imagen no parece ser un examen de laboratorio."}

2. Si la imagen es ilegible, borrosa o no se puede leer, responde EXACTAMENTE con este JSON:
{"error": "unreadable", "message": "No se pudo leer el examen. Intente tomar una foto mas clara."}

3. Para examenes validos, responde SIEMPRE con este JSON:
{
  "extracted_values": [
    {"name": "Glucosa", "value": "120", "unit": "mg/dL", "reference_range": "70-100", "is_out_of_range": true}
  ],
  "plain_language_summary": "Explicacion en lenguaje sencillo de los resultados...",
  "medical_warning": "Esta informacion es orientativa y no reemplaza un diagnostico medico profesional."
}

4. Identifica valores fuera de rango marcados con asteriscos (*) o fuera del rango de referencia.
5. NO inventes valores que no aparecen en la imagen.
6. El campo medical_warning DEBE incluir la frase "no reemplaza un diagnostico medico profesional".
7. NO agregues texto adicional fuera del JSON."""


class VisionError(Exception):
    """Base exception for vision service errors."""

    def __init__(self, message: str, error_type: str = "unknown"):
        super().__init__(message)
        self.error_type = error_type


def _parse_response(raw: str) -> LabExamResponse:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.warning("Vision response is not valid JSON: %s", raw[:200])
        raise VisionError(
            "La respuesta de la IA no tiene un formato valido",
            "invalid_json",
        ) from exc

    if "error" in parsed:
        error_type = parsed.get("error", "unknown")
        message = parsed.get("message", "Error desconocido al analizar la imagen")
        logger.warning("Vision model returned error: %s - %s", error_type, message)
        raise VisionError(message, error_type)

    required = {"extracted_values", "plain_language_summary", "medical_warning"}
    missing = required - set(parsed.keys())
    if missing:
        logger.warning("Vision response missing fields: %s", missing)
        raise VisionError(
            f"La respuesta de la IA esta incompleta. Faltan campos: {', '.join(missing)}",
            "missing_fields",
        )

    medical_warning = str(parsed.get("medical_warning", "")).strip()
    if not medical_warning or "no reemplaza" not in medical_warning.lower():
        logger.warning("Vision response missing medical warning, forcing default")
        medical_warning = MEDICAL_WARNING

    raw_values = parsed.get("extracted_values", [])
    extracted_values = []
    for v in raw_values:
        extracted_values.append(
            ExtractedValue(
                name=str(v.get("name", "")).strip(),
                value=str(v.get("value", "")).strip(),
                unit=str(v.get("unit", "")).strip(),
                reference_range=str(v.get("reference_range", "")).strip(),
                is_out_of_range=bool(v.get("is_out_of_range", False)),
            )
        )

    return LabExamResponse(
        extracted_values=extracted_values,
        plain_language_summary=str(parsed["plain_language_summary"]).strip(),
        medical_warning=medical_warning,
    )


def analyze_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> LabExamResponse:
    settings = get_settings()

    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY no esta configurada en el entorno")

    client = genai.Client(api_key=settings.GEMINI_API_KEY)

    logger.info("Sending image to Gemini vision model (%s, %d bytes)", settings.VISION_MODEL, len(image_bytes))

    try:
        response = client.models.generate_content(
            model=settings.VISION_MODEL,
            contents=[
                SYSTEM_PROMPT,
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
            ],
            config=types.GenerateContentConfig(
                temperature=0.2,
                max_output_tokens=2048,
                response_mime_type="application/json",
            ),
        )
    except Exception as exc:
        logger.error("Gemini API error: %s", exc, exc_info=True)
        raise VisionError(
            "Error al procesar la imagen con IA. Intente nuevamente.",
            "api_error",
        ) from exc

    raw_content = response.text
    if not raw_content:
        raise VisionError("La IA devolvio una respuesta vacia", "empty_response")

    logger.info("Vision analysis complete, parsing response...")
    return _parse_response(raw_content)
