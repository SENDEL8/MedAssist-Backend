from datetime import datetime, timedelta, timezone

from sqlmodel import Field, SQLModel


class VerificationCode(SQLModel, table=True):
    __tablename__ = "verification_codes"

    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(index=True, max_length=255)
    code_hash: str = Field(max_length=255)
    expires_at: datetime = Field(nullable=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    @property
    def is_expired(self) -> bool:
        now = datetime.now(timezone.utc)
        expires = self.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return now > expires

    @staticmethod
    def generate_expires(minutes: int = 10) -> datetime:
        return datetime.now(timezone.utc) + timedelta(minutes=minutes)
