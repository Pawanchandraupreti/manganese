"""Request and response schemas for persisted production scenarios."""

from datetime import datetime
from typing import Any

from pydantic import Field, field_validator

from app.analytical_tools.base import AnalyticalModel
from app.production.tools import ScenarioInput


class ScenarioCreate(ScenarioInput):
    description: str | None = Field(default=None, max_length=10_000)


class ScenarioUpdate(AnalyticalModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=10_000)
    ore_resource_tonnes: float | None = Field(default=None, gt=0)
    nominal_capacity_t_per_year: float | None = Field(default=None, gt=0)
    availability_percent: float | None = Field(default=None, ge=0, le=100)
    utilization_percent: float | None = Field(default=None, ge=0, le=100)
    ore_grade_mn_percent: float | None = Field(default=None, ge=0, le=100)
    recovery_percent: float | None = Field(default=None, ge=0, le=100)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Scenario name cannot be blank.")
        return value.strip() if value else value


class ScenarioCompareRequest(AnalyticalModel):
    scenarios: list[ScenarioInput] = Field(min_length=1, max_length=50)


class ProductionScenarioRead(AnalyticalModel):
    id: str
    project_id: str
    name: str
    description: str | None
    parameters: dict[str, Any]
    results: dict[str, Any] | None
    status: str
    created_at: datetime
