import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, status
from sqlmodel import Session, select, func

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_session
from app.core.rate_limiter import check_rate_limit
from app.models.lab_exam import LabExam, LabExamHistoryItem, LabExamResponse
from app.models.page import Page
from app.models.user import User
from app.services.vision_service import VisionError, analyze_image

logger = logging.getLogger("medassist.labs")

settings = get_settings()

router = APIRouter()

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png"}
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB


def check_vision_rate_limit(
    current_user: User = Depends(get_current_user),
):
    check_rate_limit(
        key="vision",
        max_calls=settings.VISION_RATE_LIMIT_CALLS,
        period=settings.VISION_RATE_LIMIT_PERIOD,
        user_id=current_user.id,
    )


def _detect_mime_type(content: bytes) -> str | None:
    if content[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def _validate_image_file(file: UploadFile) -> tuple[str, bytes]:
    content = file.file.read()

    if len(content) > MAX_FILE_SIZE:
        file.file.seek(0)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="La imagen es demasiado grande. Maximo 10MB.",
        )

    detected_mime = _detect_mime_type(content)

    if detected_mime is None:
        filename = file.filename or ""
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext in ("jpg", "jpeg", "png"):
            detected_mime = "image/jpeg" if ext in ("jpg", "jpeg") else "image/png"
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
    return detected_mime, content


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
        mime_type, image_bytes = _validate_image_file(file)
    except HTTPException:
        raise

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

    lab_exam = LabExam(
        user_id=current_user.id,
        extracted_values=json.dumps([v.model_dump() for v in result.extracted_values]),
        ai_summary=result.plain_language_summary,
    )
    session.add(lab_exam)
    session.commit()
    session.refresh(lab_exam)

    logger.info("Lab exam analyzed: id=%s, user_id=%s, values_count=%d", lab_exam.id, current_user.id, len(result.extracted_values))

    return result


@router.get(
    "/history",
    response_model=Page[LabExamHistoryItem],
    summary="Historial de examenes de laboratorio del usuario",
)
async def get_user_lab_exams(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    offset = (page - 1) * page_size
    limit = page_size

    total = session.exec(
        select(func.count()).select_from(LabExam).where(LabExam.user_id == current_user.id)
    ).one()

    lab_exams = session.exec(
        select(LabExam)
        .where(LabExam.user_id == current_user.id)
        .offset(offset)
        .limit(limit)
        .order_by(LabExam.created_at.desc())
    ).all()

    items = [
        LabExamHistoryItem(
            id=exam.id,
            extracted_values=json.loads(exam.extracted_values) if exam.extracted_values else [],
            plain_language_summary=exam.ai_summary,
            created_at=exam.created_at,
        )
        for exam in lab_exams
    ]

    return Page[LabExamHistoryItem](
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        has_next=(offset + limit) < total,
    )
