import logging
from math import ceil

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlmodel import Session, select, func

from app.api.deps import get_current_user
from app.core.database import get_session
from app.core.config import get_settings
from app.core.rate_limiter import check_rate_limit
from app.models.consultation import Consultation, ConsultationHistoryItem, ConsultationRequest, ConsultationResponse
from app.models.page import Page
from app.models.user import User
from app.services.ai_service import consult_ai

logger = logging.getLogger("medassist.medical")

settings = get_settings()

router = APIRouter()


def check_consultation_rate_limit(
    current_user: User = Depends(get_current_user),
):
    check_rate_limit(
        key="consultation",
        max_calls=settings.RATE_LIMIT_CALLS,
        period=settings.RATE_LIMIT_PERIOD,
        user_id=current_user.id,
    )


@router.post(
    "/consultation",
    response_model=ConsultationResponse,
    summary="Consulta de sintomas con IA",
)
async def create_consultation(
    data: ConsultationRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    _rate_limited: None = Depends(check_consultation_rate_limit),
):
    if not data.temperature and not data.heart_rate and not data.symptoms and not data.description:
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

    if ai_result.nivel_atencion == "No aplica":
        logger.info("Consulta rechazada (No aplica): user_id=%s, motivo=%s", current_user.id, ai_result.resumen)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=ai_result.resumen,
        )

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
    )
    session.add(consultation)
    session.commit()
    session.refresh(consultation)
    logger.info("Consulta creada: id=%s, user_id=%s, nivel=%s", consultation.id, current_user.id, ai_result.nivel_atencion)

    return ai_result


@router.get(
    "/consultations",
    response_model=Page[ConsultationHistoryItem],
    summary="Historial de consultas del usuario",
)
async def get_user_consultations(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    offset = (page - 1) * page_size
    limit = page_size

    total = session.exec(
        select(func.count()).select_from(Consultation).where(Consultation.user_id == current_user.id)
    ).one()

    consultations = session.exec(
        select(Consultation)
        .where(Consultation.user_id == current_user.id)
        .offset(offset)
        .limit(limit)
        .order_by(Consultation.created_at.desc())
    ).all()

    items = [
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
            created_at=c.created_at,
        )
        for c in consultations
    ]

    return Page[ConsultationHistoryItem](
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        has_next=(offset + limit) < total,
    )
