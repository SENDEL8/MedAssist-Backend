import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlmodel import Session, select

from app.api.deps import get_current_user, get_session
from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    hash_password,
    verify_password,
)
from app.models.login_attempt import LoginAttempt
from app.models.user import TokenResponse, User, UserCreate, UserLogin, UserResponse

logger = logging.getLogger("medassist.auth")

settings = get_settings()

router = APIRouter()


class RefreshRequest(BaseModel):
    refresh_token: str


class RefreshResponse(BaseModel):
    access_token: str
    refresh_token: str


def _get_today_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _check_account_locked(session: Session, email: str) -> bool:
    today = _get_today_str()
    attempt = session.exec(
        select(LoginAttempt).where(
            LoginAttempt.email == email.lower(),
            LoginAttempt.attempt_date == today,
        )
    ).first()
    if attempt is None:
        return False
    return attempt.failed_count >= settings.MAX_LOGIN_ATTEMPTS_PER_DAY


def _record_failed_login(session: Session, email: str):
    today = _get_today_str()
    attempt = session.exec(
        select(LoginAttempt).where(
            LoginAttempt.email == email.lower(),
            LoginAttempt.attempt_date == today,
        )
    ).first()
    if attempt is None:
        attempt = LoginAttempt(email=email.lower(), failed_count=1, attempt_date=today)
        session.add(attempt)
    else:
        attempt.failed_count += 1
    session.commit()
    logger.warning(
        "Failed login attempt for %s: count=%d/%d",
        email.lower(),
        attempt.failed_count,
        settings.MAX_LOGIN_ATTEMPTS_PER_DAY,
    )


def _reset_failed_logins(session: Session, email: str):
    today = _get_today_str()
    attempt = session.exec(
        select(LoginAttempt).where(
            LoginAttempt.email == email.lower(),
            LoginAttempt.attempt_date == today,
        )
    ).first()
    if attempt is not None:
        session.delete(attempt)
        session.commit()


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Registrar nuevo usuario",
)
async def register(
    data: UserCreate,
    session: Session = Depends(get_session),
):
    existing = session.exec(select(User).where(User.email == data.email.lower())).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe una cuenta con ese correo electronico",
        )

    user = User(
        email=data.email.lower(),
        hashed_password=hash_password(data.password),
        full_name=data.full_name,
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    logger.info("Nuevo usuario registrado: id=%s", user.id)

    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            created_at=user.created_at,
        ),
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Inicio de sesion",
)
async def login(
    data: UserLogin,
    session: Session = Depends(get_session),
):
    email = data.email.lower()

    if _check_account_locked(session, email):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiados intentos fallidos. Intente nuevamente manana o resetee su contrasena.",
        )

    user = session.exec(select(User).where(User.email == email)).first()
    if not user or not verify_password(data.password, user.hashed_password):
        _record_failed_login(session, email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Correo o contrasena incorrectos",
        )

    _reset_failed_logins(session, email)
    logger.info("Usuario inicio sesion: id=%s", user.id)

    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            created_at=user.created_at,
        ),
    )


@router.post(
    "/refresh",
    response_model=RefreshResponse,
    summary="Renovar token de acceso",
)
async def refresh_token(
    data: RefreshRequest,
    session: Session = Depends(get_session),
):
    user_id = decode_refresh_token(data.refresh_token)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de renovacion invalido o expirado",
        )

    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario no encontrado",
        )

    new_access_token = create_access_token(user.id)
    new_refresh_token = create_refresh_token(user.id)

    logger.info("Token renovado: id=%s", user.id)

    return RefreshResponse(
        access_token=new_access_token,
        refresh_token=new_refresh_token,
    )


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Obtener perfil del usuario actual",
)
async def get_me(
    current_user: User = Depends(get_current_user),
):
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        created_at=current_user.created_at,
    )
