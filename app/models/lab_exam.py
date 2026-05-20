from datetime import datetime, timezone

from pydantic import BaseModel, Field
from sqlmodel import Field, SQLModel


class LabExam(SQLModel, table=True):
    __tablename__ = "lab_exams"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    image_path: str | None = Field(default=None, max_length=500)
    extracted_values: str = Field(max_length=5000, default="[]")
    ai_summary: str = Field(max_length=3000, default="")
    ai_warning: str = Field(max_length=2000, default="")
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class ExtractedValue(BaseModel):
    name: str
    value: str
    unit: str
    reference_range: str
    is_out_of_range: bool


class LabExamResponse(BaseModel):
    extracted_values: list[ExtractedValue]
    plain_language_summary: str
    medical_warning: str


class LabExamHistoryItem(BaseModel):
    id: int
    extracted_values: list[ExtractedValue]
    plain_language_summary: str
    medical_warning: str
    created_at: datetime
