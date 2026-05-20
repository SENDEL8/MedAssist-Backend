from pydantic_settings import BaseSettings
from pydantic import field_validator
from functools import lru_cache
import os


class Settings(BaseSettings):
    DATABASE_URL: str = ""
    DATABASE_USER: str = ""
    DATABASE_PASS: str = ""
    DATABASE_NAME: str = "medassist"
    DATABASE_PORT: int = 5432
    DATABASE_HOST: str = "localhost"

    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24

    SENTRY_DSN: str = ""
    ALLOWED_ORIGINS: str = "http://localhost:8081,http://localhost:3000"

    RATE_LIMIT_CALLS: int = 5
    RATE_LIMIT_PERIOD: int = 60

    IA_API_KEY: str = ""
    AI_MODEL: str = "llama-3.1-8b-instant"

    GEMINI_API_KEY: str = ""
    VISION_MODEL: str = "gemini-2.0-flash"
    VISION_RATE_LIMIT_CALLS: int = 3
    VISION_RATE_LIMIT_PERIOD: int = 60

    UPLOAD_DIR: str = ""

    @property
    def database_url(self) -> str:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        if not self.DATABASE_PASS:
            raise ValueError(
                "Se requiere DATABASE_PASS o DATABASE_URL. "
                "Cree un archivo .env basado en .env.example"
            )
        return (
            f"postgresql+psycopg://{self.DATABASE_USER}:{self.DATABASE_PASS}"
            f"@{self.DATABASE_HOST}:{self.DATABASE_PORT}/{self.DATABASE_NAME}"
        )

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]

    @property
    def upload_dir(self) -> str:
        if self.UPLOAD_DIR:
            resolved = os.path.realpath(self.UPLOAD_DIR)
        else:
            base = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
            resolved = os.path.realpath(os.path.join(base, "uploads", "lab_exams"))

        if not resolved.startswith(os.path.realpath(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))):
            raise ValueError(
                f"UPLOAD_DIR debe estar dentro del directorio del proyecto. Recibido: {resolved}"
            )

        return resolved

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        if not v:
            raise ValueError(
                "SECRET_KEY debe estar configurada en el entorno. "
                "Genere una con: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
            )
        if len(v) < 32:
            raise ValueError("SECRET_KEY debe tener al menos 32 caracteres")
        return v

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
