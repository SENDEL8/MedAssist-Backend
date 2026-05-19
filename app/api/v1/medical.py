import logging
import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlmodel import Session, select

from app.api.deps import get_current_user
from app.core.database import get_session
from app.core.config import get_settings
from app.models.consultation import Consultation, ConsultationHistoryItem, ConsultationRequest, ConsultationResponse
from app.models.user import User
from app.services.ai_service import consult_ai

logger = logging.getLogger("medassist.medical")

settings = get_settings()

router = APIRouter()

# Simple in-memory rate limiter
_rate_limit_store: dict[str, list[float]] = defaultdict(list)


def check_rate_limit(request: Request):
    """Rate limit: N requests per period seconds, keyed by client IP."""
    client_ip = request.client.host if request.client else "unknown"
    now = time.time()
    period = settings.RATE_LIMIT_PERIOD
    max_calls = settings.RATE_LIMIT_CALLS

    # Clean old entries
    _rate_limit_store[client_ip] = [
        t for t in _rate_limit_store[client_ip] if now - t < period
    ]

    if len(_rate_limit_store[client_ip]) >= max_calls:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Demasiadas consultas. Limite: {max_calls} cada {period} segundos.",
        )

    _rate_limit_store[client_ip].append(now)


@router.post(
    "/consultation",
    response_model=ConsultationResponse,
    summary="Consulta de sintomas con IA",
    dependencies=[Depends(check_rate_limit)],
)
async def create_consultation(
    data: ConsultationRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    if not data.temperature and not data.heart_rate and not data.symptoms.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Debe proporcionar al menos un signo vital o descripcion de sintomas",
        )

    try:
        ai_result = consult_ai(data)
    except ValueError as exc:
        logger.warning("AI validation error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except RuntimeError as exc:
        logger.error("AI service misconfiguration: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error de configuracion del servicio de IA",
        ) from exc
    except Exception as exc:
        logger.error("AI service error: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Error al procesar la consulta con IA. Intente nuevamente.",
        ) from exc

    consultation = Consultation(
        user_id=current_user.id,
        age=data.age,
        gender=data.gender,
        temperature=data.temperature,
        heart_rate=data.heart_rate,
        systolic_bp=data.systolic_bp,
        diastolic_bp=data.diastolic_bp,
        symptoms=", ".join(data.symptoms),
        description=data.description or "",
        ai_summary=ai_result.resumen,
        ai_level=ai_result.nivel_atencion,
        ai_recommendation=ai_result.recomendacion,
        ai_warning=ai_result.advertencia,
    )
    session.add(consultation)
    session.commit()
    session.refresh(consultation)

    logger.info("Consulta creada: id=%s, user_id=%s, nivel=%s", consultation.id, current_user.id, ai_result.nivel_atencion)

    return ai_result


@router.get(
    "/consultations",
    response_model=list[ConsultationHistoryItem],
    summary="Historial de consultas del usuario",
)
async def get_user_consultations(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    consultations = session.exec(
        select(Consultation)
        .where(Consultation.user_id == current_user.id)
        .order_by(Consultation.created_at.desc())
    ).all()

    return [
        ConsultationHistoryItem(
            id=c.id,
            age=c.age,
            gender=c.gender,
            temperature=c.temperature,
            heart_rate=c.heart_rate,
            systolic_bp=c.systolic_bp,
            diastolic_bp=c.diastolic_bp,
            symptoms=c.symptoms,
            description=c.description,
            resumen=c.ai_summary,
            nivel_atencion=c.ai_level,
            recomendacion=c.ai_recommendation,
            advertencia=c.ai_warning,
            created_at=c.created_at,
        )
        for c in consultations
    ]
