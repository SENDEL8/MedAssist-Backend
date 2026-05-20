import json
import logging
import os
import time
import uuid
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from sqlmodel import Session, select

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_session
from app.models.lab_exam import LabExam, LabExamHistoryItem, LabExamResponse
from app.models.user import User
from app.services.vision_service import VisionError, analyze_image

logger = logging.getLogger("medassist.labs")

settings = get_settings()

router = APIRouter()

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png"}
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB

# Simple in-memory rate limiter for vision endpoint keyed by user_id
_vision_rate_limit_store: dict[int, list[float]] = defaultdict(list)


def check_vision_rate_limit(
    current_user: User = Depends(get_current_user),
):
    """Rate limit: N requests per period seconds for vision endpoint, keyed by authenticated user_id."""
    user_id = current_user.id
    now = time.time()
    period = settings.VISION_RATE_LIMIT_PERIOD
    max_calls = settings.VISION_RATE_LIMIT_CALLS

    _vision_rate_limit_store[user_id] = [
        t for t in _vision_rate_limit_store[user_id] if now - t < period
    ]

    if len(_vision_rate_limit_store[user_id]) >= max_calls:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Demasiadas solicitudes. Espere un momento. Limite: {max_calls} cada {period} segundos.",
        )

    _vision_rate_limit_store[user_id].append(now)


def _detect_mime_type(content: bytes) -> str | None:
    """Detect MIME type from image magic bytes."""
    if content[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def _validate_image_file(file: UploadFile) -> str:
    """Validate uploaded image file. Returns detected MIME type if valid."""
    content = file.file.read()

    if len(content) > MAX_FILE_SIZE:
        file.file.seek(0)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="La imagen es demasiado grande. Maximo 10MB.",
        )

    # Detect MIME type from magic bytes (more reliable than client-provided content_type)
    detected_mime = _detect_mime_type(content)

    if detected_mime is None:
        # Fallback: check file extension from filename
        filename = file.filename or ""
        ext = os.path.splitext(filename)[1].lower()
        if ext in ALLOWED_EXTENSIONS:
            detected_mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
        else:
            file.file.seek(0)
            logger.warning(
                "Rejected upload: unrecognized format (content_type=%s, filename=%s)",
                file.content_type,
                filename,
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Formato no soportado. Use JPG o PNG.",
            )

    if detected_mime not in ("image/jpeg", "image/png"):
        file.file.seek(0)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Formato no soportado. Use JPG o PNG.",
        )

    file.file.seek(0)
    logger.info("Image validated: mime_type=%s, size=%d bytes", detected_mime, len(content))
    return detected_mime


def _save_image(image_bytes: bytes, mime_type: str) -> str:
    """Save image to uploads directory. Returns relative file path."""
    upload_dir = settings.upload_dir
    os.makedirs(upload_dir, exist_ok=True)

    ext = "jpg" if mime_type == "image/jpeg" else "png"
    filename = f"{uuid.uuid4()}.{ext}"
    file_path = os.path.join(upload_dir, filename)

    with open(file_path, "wb") as f:
        f.write(image_bytes)

    return f"uploads/lab_exams/{filename}"


@router.post(
    "/analyze",
    response_model=LabExamResponse,
    summary="Analizar examen de laboratorio con IA",
)
async def analyze_lab_exam(
    file: UploadFile,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    _rate_limited: None = Depends(check_vision_rate_limit),
):
    try:
        mime_type = _validate_image_file(file)
    except HTTPException:
        raise

    image_bytes = file.file.read()

    try:
        result = analyze_image(image_bytes, mime_type)
    except VisionError as exc:
        logger.warning("Vision analysis error: %s (%s)", exc, exc.error_type)
        if exc.error_type in ("no_lab_exam", "unreadable"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Error al procesar la imagen con IA. Intente nuevamente.",
        ) from exc
    except RuntimeError as exc:
        logger.error("Vision service misconfiguration: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Servicio de vision no configurado. Contacte al administrador.",
        ) from exc
    except Exception as exc:
        logger.error("Vision service error: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Error al procesar la imagen con IA. Intente nuevamente.",
        ) from exc

    image_path = _save_image(image_bytes, mime_type)

    lab_exam = LabExam(
        user_id=current_user.id,
        image_path=image_path,
        extracted_values=json.dumps([v.model_dump() for v in result.extracted_values]),
        ai_summary=result.plain_language_summary,
        ai_warning=result.medical_warning,
    )
    session.add(lab_exam)
    session.commit()
    session.refresh(lab_exam)

    logger.info("Lab exam analyzed: id=%s, user_id=%s, values_count=%d", lab_exam.id, current_user.id, len(result.extracted_values))

    return result


@router.get(
    "/history",
    response_model=list[LabExamHistoryItem],
    summary="Historial de examenes de laboratorio del usuario",
)
async def get_user_lab_exams(
    skip: int = 0,
    limit: int = 50,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    limit = min(limit, 100)  # Cap at 100

    lab_exams = session.exec(
        select(LabExam)
        .where(LabExam.user_id == current_user.id)
        .offset(skip)
        .limit(limit)
        .order_by(LabExam.created_at.desc())
    ).all()

    return [
        LabExamHistoryItem(
            id=exam.id,
            image_path=exam.image_path,
            extracted_values=json.loads(exam.extracted_values) if exam.extracted_values else [],
            plain_language_summary=exam.ai_summary,
            medical_warning=exam.ai_warning,
            created_at=exam.created_at,
        )
        for exam in lab_exams
    ]
