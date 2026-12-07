"""Persisted, explicitly unclassified resource assessment contracts."""

from datetime import datetime
from typing import Any

from pydantic import Field, field_validator

from app.analytical_tools.base import AnalyticalModel


class ReserveAssessmentCreate(AnalyticalModel):
    methodology: str = Field(min_length=1, max_length=100)
    evidence_summary: str = Field(min_length=1, max_length=10000)
    confidence_score: float = Field(ge=0, le=1)
    resource_estimate: dict[str, Any]
    assumptions: list[str] = Field(min_length=1, max_length=100)

    @field_validator("methodology", "evidence_summary")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be blank.")
        return value

    @field_validator("assumptions")
    @classmethod
    def trim_assumptions(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value if item.strip()]
        if not cleaned:
            raise ValueError("At least one explicit assumption is required.")
        return cleaned


class ReserveAssessmentRead(AnalyticalModel):
    id: str
    project_id: str
    methodology: str | None
    evidence_summary: str | None
    confidence_score: float | None
    resource_estimate: dict[str, Any] | None
    assumptions: list[str] | dict[str, Any] | None
    status: str | None
    created_at: datetime
