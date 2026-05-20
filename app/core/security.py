from datetime import datetime, timedelta, timezone
from typing import Optional
import logging
import secrets

import bcrypt
from jose import JWTError, jwt

from app.core.config import get_settings

logger = logging.getLogger("medassist.security")


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))


def create_access_token(subject: int, expires_delta: Optional[timedelta] = None) -> str:
    settings = get_settings()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode = {"sub": str(subject), "exp": expire, "type": "access"}
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_refresh_token(subject: int) -> str:
    """Create a refresh token with 7-day expiry."""
    settings = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(days=7)
    jti = secrets.token_urlsafe(32)
    to_encode = {"sub": str(subject), "exp": expire, "type": "refresh", "jti": jti}
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> Optional[int]:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") != "access":
            return None
        user_id = payload.get("sub")
        if user_id is None:
            return None
        return int(user_id)
    except JWTError as e:
        logger.debug("Error al decodificar JWT: %s", e)
        return None
    except ValueError:
        return None


def decode_refresh_token(token: str) -> Optional[int]:
    """Decode and validate a refresh token. Returns user_id or None."""
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") != "refresh":
            return None
        user_id = payload.get("sub")
        if user_id is None:
            return None
        return int(user_id)
    except JWTError as e:
        logger.warning("Error al decodificar token de renovacion: %s", e)
        return None
    except ValueError:
        return None
