from datetime import date, datetime, timezone
import re

from pydantic import BaseModel, EmailStr, field_validator
from sqlmodel import Field, SQLModel
from sqlalchemy import event


def _sanitize_name(v: str) -> str:
    """Strip HTML tags and trim whitespace from name fields."""
    cleaned = re.sub(r"<[^>]+>", "", v)
    return cleaned.strip()


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True, max_length=255)
    hashed_password: str = Field(max_length=255)
    full_name: str = Field(max_length=200)
    birth_date: date | None = Field(default=None)
    gender: str | None = Field(default=None, max_length=20)
    is_verified: bool = Field(default=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


@event.listens_for(User, "before_update")
def receive_before_update(mapper, connection, target):
    target.updated_at = datetime.now(timezone.utc)


class UserCreate(SQLModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=200)
    birth_date: date | None = Field(default=None)
    gender: str | None = Field(default=None, max_length=20)

    @field_validator("full_name")
    @classmethod
    def sanitize_full_name(cls, v: str) -> str:
        return _sanitize_name(v)

    @field_validator("password")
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


class UserLogin(SQLModel):
    email: EmailStr
    password: str = Field(min_length=1)


class UserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    birth_date: date | None = None
    gender: str | None = None
    age: int | None = None
    created_at: datetime


class PrefillResponse(BaseModel):
    age: int | None = None
    gender: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str = ""
    token_type: str = "bearer"
    user: UserResponse
