"""API schemas for project CRUD and summaries."""

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.analytical_tools.base import AnalyticalModel


class ProjectCreate(AnalyticalModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10000)
    config: dict[str, Any] | None = None


class ProjectUpdate(AnalyticalModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10000)
    status: Literal["active", "archived"] | None = None
    config: dict[str, Any] | None = None


class ProjectRead(AnalyticalModel):
    id: str
    name: str
    description: str | None
    owner_id: str
    status: str
    config: dict[str, Any] | None
    membership_role: str
    created_at: datetime
    updated_at: datetime


class ProjectSummary(AnalyticalModel):
    project: ProjectRead
    mining_areas: int
    datasets: int
    drill_holes: int
    geological_samples: int
    spatial_layers: int
