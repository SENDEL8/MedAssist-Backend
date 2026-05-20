from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator
from sqlmodel import Field, SQLModel


class Consultation(SQLModel, table=True):
    __tablename__ = "consultations"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    age: int | None = Field(default=None)
    gender: str | None = Field(default=None, max_length=20)
    temperature: float | None = Field(default=None)
    heart_rate: int | None = Field(default=None)
    systolic_bp: int | None = Field(default=None)
    diastolic_bp: int | None = Field(default=None)
    symptoms: str = Field(max_length=2000, default="")
    description: str = Field(max_length=2000, default="")
    ai_summary: str = Field(max_length=2000, default="")
    ai_level: str = Field(max_length=200, default="")
    ai_recommendation: str = Field(max_length=2000, default="")
    ai_warning: str = Field(max_length=2000, default="")
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class ConsultationRequest(BaseModel):
    age: int = Field(description="Edad del paciente")
    gender: str = Field(description="Genero del paciente")
    temperature: float = Field(description="Temperatura corporal en Celsius")
    heart_rate: int = Field(description="Ritmo cardiaco en BPM")
    systolic_bp: int | None = Field(default=None, description="Presion arterial sistolica")
    diastolic_bp: int | None = Field(default=None, description="Presion arterial diastolica")
    symptoms: list[str] = Field(min_length=1, description="Lista de sintomas seleccionados")
    description: str | None = Field(default=None, max_length=2000, description="Descripcion adicional")

    @field_validator("age")
    @classmethod
    def validate_age(cls, v: int) -> int:
        if v < 0 or v > 120:
            raise ValueError("Edad fuera de rango realista (0 - 120 anos)")
        return v

    @field_validator("gender")
    @classmethod
    def validate_gender(cls, v: str) -> str:
        mapping = {
            "masculino": "Masculino",
            "m": "Masculino",
            "male": "Masculino",
            "hombre": "Masculino",
            "varon": "Masculino",
            "femenino": "Femenino",
            "f": "Femenino",
            "female": "Femenino",
            "mujer": "Femenino",
        }
        normalized = mapping.get(v.lower().strip(), v)
        if normalized not in ("Masculino", "Femenino"):
            raise ValueError("Genero debe ser Masculino o Femenino")
        return normalized

    @field_validator("temperature")
    @classmethod
    def validate_temperature(cls, v: float) -> float:
        if v < 34.0 or v > 43.0:
            raise ValueError("Temperatura fuera de rango realista (34.0 - 43.0 C)")
        return v

    @field_validator("heart_rate")
    @classmethod
    def validate_heart_rate(cls, v: int) -> int:
        if v < 30 or v > 220:
            raise ValueError("Ritmo cardiaco fuera de rango realista (30 - 220 BPM)")
        return v

    @field_validator("systolic_bp")
    @classmethod
    def validate_systolic_bp(cls, v: int | None) -> int | None:
        if v is not None and (v < 70 or v > 260):
            raise ValueError("Presion sistolica fuera de rango realista (70 - 260 mmHg)")
        return v

    @field_validator("diastolic_bp")
    @classmethod
    def validate_diastolic_bp(cls, v: int | None) -> int | None:
        if v is not None and (v < 40 or v > 160):
            raise ValueError("Presion diastolica fuera de rango realista (40 - 160 mmHg)")
        return v

    @field_validator("symptoms")
    @classmethod
    def validate_symptoms_not_empty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("Debe seleccionar al menos un sintoma")
        return v


class ConsultationHistoryItem(BaseModel):
    id: int
    age: int | None
    gender: str | None
    temperature: float | None
    heart_rate: int | None
    systolic_bp: int | None
    diastolic_bp: int | None
    symptoms: str
    description: str
    resumen: str
    nivel_atencion: str
    recomendacion: str
    advertencia: str
    created_at: datetime


class ConsultationResponse(BaseModel):
    resumen: str
    nivel_atencion: str
    recomendacion: str
    advertencia: str
