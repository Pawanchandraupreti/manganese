"""Schemas for generated project reports."""

from datetime import datetime
from typing import Any

from pydantic import Field, field_validator

from app.analytical_tools.base import AnalyticalModel


class ReportGenerateRequest(AnalyticalModel):
    title: str | None = Field(default=None, max_length=255)

    @field_validator("title")
    @classmethod
    def trim_title(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Report title cannot be blank.")
        return value.strip() if value else value


class ReportRead(AnalyticalModel):
    id: str
    project_id: str
    title: str
    report_type: str | None
    content: dict[str, Any] | None
    status: str
    created_at: datetime
