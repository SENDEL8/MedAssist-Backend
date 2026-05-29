import logging
import re
import secrets
from datetime import date, datetime, timezone
from hashlib import sha256

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlmodel import Session, select

from app.api.deps import get_current_user, get_session
from app.core.config import get_settings
from app.core.email import send_password_reset_email, send_verification_email
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    hash_password,
    verify_password,
)
from app.models.login_attempt import LoginAttempt
from app.models.user import PrefillResponse, TokenResponse, User, UserCreate, UserLogin, UserResponse
from app.models.verification_code import VerificationCode

logger = logging.getLogger("medassist.auth")

settings = get_settings()

router = APIRouter()

CODE_EXPIRE_MINUTES = 10


def _compute_age(birth_date: date | None) -> int | None:
    if birth_date is None:
        return None
    today = date.today()
    return today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))


class RefreshRequest(BaseModel):
    refresh_token: str


class RefreshResponse(BaseModel):
    access_token: str
    refresh_token: str


class VerifyRequest(BaseModel):
    email: EmailStr
    code: str


class ResendRequest(BaseModel):
    email: EmailStr


class RegisterResponse(BaseModel):
    message: str
    email: str


class UpdateProfileRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    birth_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    gender: str | None = Field(default=None, max_length=20)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if not any(c.isupper() for c in v):
            raise ValueError("La contrasena debe contener al menos una letra mayuscula")
        if not any(c.islower() for c in v):
            raise ValueError("La contrasena debe contener al menos una letra minuscula")
        if not any(c.isdigit() for c in v):
            raise ValueError("La contrasena debe contener al menos un numero")
        if not any(c in "!@#$%^&*()_+-=[]{}|;:,.<>?" for c in v):
            raise ValueError("La contrasena debe contener al menos un caracter especial (!@#$%^&*...)")
        return v


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    code: str
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if not any(c.isupper() for c in v):
            raise ValueError("La contrasena debe contener al menos una letra mayuscula")
        if not any(c.islower() for c in v):
            raise ValueError("La contrasena debe contener al menos una letra minuscula")
        if not any(c.isdigit() for c in v):
            raise ValueError("La contrasena debe contener al menos un numero")
        if not any(c in "!@#$%^&*()_+-=[]{}|;:,.<>?" for c in v):
            raise ValueError("La contrasena debe contener al menos un caracter especial (!@#$%^&*...)")
        return v


def _hash_code(code: str) -> str:
    return sha256(code.encode()).hexdigest()


def _generate_code() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(6))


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


def _send_code(session: Session, email: str) -> bool:
    session.exec(
        select(VerificationCode).where(VerificationCode.email == email.lower())
    ).all()
    for vc in session.exec(
        select(VerificationCode).where(VerificationCode.email == email.lower())
    ).all():
        session.delete(vc)
    session.commit()

    code = _generate_code()
    vc = VerificationCode(
        email=email.lower(),
        code_hash=_hash_code(code),
        expires_at=VerificationCode.generate_expires(CODE_EXPIRE_MINUTES),
    )
    session.add(vc)
    session.commit()

    return send_verification_email(email, code)


def _send_password_reset_code(session: Session, email: str) -> bool:
    for vc in session.exec(
        select(VerificationCode).where(VerificationCode.email == email.lower())
    ).all():
        session.delete(vc)
    session.commit()

    code = _generate_code()
    vc = VerificationCode(
        email=email.lower(),
        code_hash=_hash_code(code),
        expires_at=VerificationCode.generate_expires(CODE_EXPIRE_MINUTES),
    )
    session.add(vc)
    session.commit()

    return send_password_reset_email(email, code)


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Registrar nuevo usuario",
)
async def register(
    data: UserCreate,
    session: Session = Depends(get_session),
):
    email = data.email.lower()
    existing = session.exec(select(User).where(User.email == email)).first()
    if existing:
        if existing.is_verified:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Ya existe una cuenta verificada con ese correo electronico",
            )
        session.delete(existing)
        session.commit()
        logger.info("Cuenta no verificada eliminada para re-registro: email=%s", email)

    user = User(
        email=email,
        hashed_password=hash_password(data.password),
        full_name=data.full_name,
        birth_date=data.birth_date,
        gender=data.gender,
        is_verified=False,
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    sent = _send_code(session, user.email)
    if not sent:
        logger.warning("No se pudo enviar el codigo de verificacion a %s", user.email)

    logger.info("Nuevo usuario registrado (pendiente verificacion): id=%s", user.id)

    return RegisterResponse(
        message="Registro exitoso. Revisa tu email para el codigo de verificacion.",
        email=user.email,
    )


@router.post(
    "/verify-email",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Verificar email con codigo",
)
async def verify_email(
    data: VerifyRequest,
    session: Session = Depends(get_session),
):
    email = data.email.lower()

    user = session.exec(select(User).where(User.email == email)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuario no encontrado",
        )

    if user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este correo ya fue verificado",
        )

    vc = session.exec(
        select(VerificationCode)
        .where(VerificationCode.email == email)
        .order_by(VerificationCode.created_at.desc())
    ).first()

    if not vc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No hay codigo de verificacion pendiente. Solicita uno nuevo.",
        )

    if vc.is_expired:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El codigo expiro. Solicita uno nuevo.",
        )

    if vc.code_hash != _hash_code(data.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Codigo incorrecto",
        )

    user.is_verified = True
    session.delete(vc)
    session.commit()

    logger.info("Usuario verificado: id=%s", user.id)

    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            birth_date=user.birth_date,
            gender=user.gender,
            age=_compute_age(user.birth_date),
            created_at=user.created_at,
        ),
    )


@router.post(
    "/resend-code",
    status_code=status.HTTP_200_OK,
    summary="Reenviar codigo de verificacion",
)
async def resend_code(
    data: ResendRequest,
    session: Session = Depends(get_session),
):
    email = data.email.lower()

    user = session.exec(select(User).where(User.email == email)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuario no encontrado",
        )

    if user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este correo ya fue verificado",
        )

    sent = _send_code(session, email)
    if not sent:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No se pudo enviar el codigo. Verifica la configuracion SMTP.",
        )

    return {"message": "Codigo reenviado. Revisa tu email."}


@router.post(
    "/forgot-password",
    status_code=status.HTTP_200_OK,
    summary="Solicitar codigo para restablecer contrasena",
)
async def forgot_password(
    data: ForgotPasswordRequest,
    session: Session = Depends(get_session),
):
    email = data.email.lower()

    user = session.exec(select(User).where(User.email == email)).first()
    if not user or not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No existe una cuenta verificada con ese correo electronico",
        )

    sent = _send_password_reset_code(session, email)
    if not sent:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No se pudo enviar el codigo. Verifica la configuracion SMTP.",
        )

    logger.info("Codigo de restablecimiento enviado: email=%s", email)

    return {"message": "Codigo enviado. Revisa tu email para restablecer tu contrasena."}


@router.post(
    "/reset-password",
    status_code=status.HTTP_200_OK,
    summary="Restablecer contrasena con codigo",
)
async def reset_password(
    data: ResetPasswordRequest,
    session: Session = Depends(get_session),
):
    email = data.email.lower()

    user = session.exec(select(User).where(User.email == email)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuario no encontrado",
        )

    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La cuenta no esta verificada. Verifica tu email primero.",
        )

    vc = session.exec(
        select(VerificationCode)
        .where(VerificationCode.email == email)
        .order_by(VerificationCode.created_at.desc())
    ).first()

    if not vc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No hay codigo de restablecimiento pendiente. Solicita uno nuevo.",
        )

    if vc.is_expired:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El codigo expiro. Solicita uno nuevo.",
        )

    if vc.code_hash != _hash_code(data.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Codigo incorrecto",
        )

    user.hashed_password = hash_password(data.new_password)
    session.delete(vc)
    _reset_failed_logins(session, email)
    session.commit()

    logger.info("Contrasena restablecida: id=%s", user.id)

    return {"message": "Contrasena restablecida exitosamente."}


@router.post(
    "/change-password",
    status_code=status.HTTP_200_OK,
    summary="Cambiar contrasena (usuario autenticado)",
)
async def change_password(
    data: ChangePasswordRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    if not verify_password(data.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La contrasena actual no es correcta",
        )

    current_user.hashed_password = hash_password(data.new_password)
    session.commit()

    logger.info("Contrasena cambiada: id=%s", current_user.id)

    return {"message": "Contrasena actualizada exitosamente."}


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

    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Debes verificar tu email antes de iniciar sesion",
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
            birth_date=user.birth_date,
            gender=user.gender,
            age=_compute_age(user.birth_date),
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
        birth_date=current_user.birth_date,
        gender=current_user.gender,
        age=_compute_age(current_user.birth_date),
        created_at=current_user.created_at,
    )


@router.patch(
    "/me",
    response_model=UserResponse,
    summary="Actualizar perfil del usuario actual",
)
async def update_me(
    data: dict,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    logger.warning("update_me body: %s", data)
    birth_date_str = data.get("birth_date")
    gender_str = data.get("gender")
    full_name_str = data.get("full_name")
    now = datetime.now(timezone.utc).date()

    if full_name_str is not None:
        if not isinstance(full_name_str, str) or len(full_name_str) < 1:
            raise HTTPException(status_code=422, detail="full_name debe tener al menos 1 caracter")
        current_user.full_name = full_name_str

    if birth_date_str is not None:
        if not isinstance(birth_date_str, str):
            raise HTTPException(status_code=422, detail="Formato de fecha invalido")
        match_dmy = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", birth_date_str)
        match_ymd = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", birth_date_str)
        if match_dmy:
            day, month, year = int(match_dmy.group(1)), int(match_dmy.group(2)), int(match_dmy.group(3))
            try:
                parsed = date(year, month, day)
            except ValueError:
                raise HTTPException(status_code=422, detail="Fecha de nacimiento no valida")
        elif match_ymd:
            try:
                parsed = datetime.strptime(birth_date_str, "%Y-%m-%d").date()
            except ValueError:
                raise HTTPException(status_code=422, detail="Fecha de nacimiento no valida")
        else:
            raise HTTPException(status_code=422, detail="Formato de fecha invalido. Use DD/MM/AAAA")
        if parsed > now:
            raise HTTPException(status_code=422, detail="La fecha de nacimiento no puede ser futura")
        if parsed < datetime(1900, 1, 1).date():
            raise HTTPException(status_code=422, detail="Fecha de nacimiento no valida")
        current_user.birth_date = parsed

    if gender_str is not None:
        if not isinstance(gender_str, str) or len(gender_str) > 20:
            raise HTTPException(status_code=422, detail="Genero invalido")
        current_user.gender = gender_str
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    logger.info("Perfil actualizado: id=%s", current_user.id)
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        birth_date=current_user.birth_date,
        gender=current_user.gender,
        age=_compute_age(current_user.birth_date),
        created_at=current_user.created_at,
    )


@router.get(
    "/me/prefill",
    response_model=PrefillResponse,
    summary="Obtener datos para autocompletar consulta",
)
async def get_prefill(
    current_user: User = Depends(get_current_user),
):
    return PrefillResponse(
        age=_compute_age(current_user.birth_date),
        gender=current_user.gender,
    )
