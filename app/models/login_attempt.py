from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


class LoginAttempt(SQLModel, table=True):
    __tablename__ = "login_attempts"

    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(index=True, max_length=255)
    failed_count: int = Field(default=0)
    attempt_date: str = Field(max_length=10)
