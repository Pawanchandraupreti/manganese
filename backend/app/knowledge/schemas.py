"""Public request and response contracts for project knowledge."""

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.analytical_tools.base import AnalyticalModel


MEMORY_TYPES = ("objective", "finding", "assumption", "decision", "risk", "issue", "scenario",
                "geological_observation")
MemoryType = Literal["objective", "finding", "assumption", "decision", "risk", "issue", "scenario",
                     "geological_observation"]


class MemoryCreate(AnalyticalModel):
    memory_type: MemoryType
    key: str = Field(min_length=1, max_length=255)
    value: str = Field(min_length=1, max_length=20_000)
    source: str | None = Field(default=None, max_length=255)
    agent_type: str | None = Field(default=None, max_length=30)

    @field_validator("key", "value")
    @classmethod
    def trim_text(cls, value: str) -> str:
        return value.strip()


class MemoryUpdate(AnalyticalModel):
    memory_type: MemoryType | None = None
    key: str | None = Field(default=None, min_length=1, max_length=255)
    value: str | None = Field(default=None, min_length=1, max_length=20_000)
    source: str | None = Field(default=None, max_length=255)
    agent_type: str | None = Field(default=None, max_length=30)

    @field_validator("key", "value")
    @classmethod
    def trim_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None


class MemoryRead(AnalyticalModel):
    id: str
    project_id: str
    memory_type: MemoryType
    key: str
    value: str | None
    source: str | None
    agent_type: str | None
    created_at: datetime
    relevance_score: float | None = None


class KnowledgeDocumentRead(AnalyticalModel):
    id: str
    project_id: str
    name: str
    file_type: str | None
    file_size: int | None
    status: str
    page_count: int | None
    chunk_count: int | None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class KnowledgeSearchRequest(AnalyticalModel):
    query: str = Field(min_length=1, max_length=4000)
    limit: int = Field(default=5, ge=1, le=20)

    @field_validator("query")
    @classmethod
    def trim_query(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Search query cannot be blank.")
        return value
