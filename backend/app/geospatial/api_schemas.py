"""Schemas for mining-area, spatial-layer, and geospatial analysis APIs."""

from typing import Any

from pydantic import Field

from app.analytical_tools.base import AnalyticalModel
from app.agents.geospatial_agent import GeospatialAgentInput


class MiningAreaCreate(AnalyticalModel):
    name: str = Field(min_length=1, max_length=255)
    boundary_geojson: dict[str, Any]
    metadata: dict[str, Any] | None = None


class MiningAreaUpdate(AnalyticalModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    boundary_geojson: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None


class MiningAreaRead(AnalyticalModel):
    id: str
    project_id: str
    name: str
    boundary_geojson: dict[str, Any] | None
    area_sq_km: float | None
    metadata: dict[str, Any] | None


class SpatialLayerCreate(AnalyticalModel):
    name: str = Field(min_length=1, max_length=255)
    layer_type: str | None = Field(default=None, max_length=50)
    geojson: dict[str, Any]
    style: dict[str, Any] | None = None
    visible: bool = True
    order: int | None = None


class SpatialLayerUpdate(AnalyticalModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    layer_type: str | None = Field(default=None, max_length=50)
    geojson: dict[str, Any] | None = None
    style: dict[str, Any] | None = None
    visible: bool | None = None
    order: int | None = None


class SpatialLayerRead(AnalyticalModel):
    id: str
    project_id: str
    name: str
    layer_type: str | None
    geojson: dict[str, Any]
    style: dict[str, Any] | None
    visible: bool
    order: int | None


class GeospatialAnalysisRequest(GeospatialAgentInput):
    pass
