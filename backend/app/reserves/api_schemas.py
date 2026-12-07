"""Drill-hole collar and geological sample API schemas."""

from typing import Any

from pydantic import Field, model_validator

from app.analytical_tools.base import AnalyticalModel


class DrillHoleCreate(AnalyticalModel):
    name: str = Field(min_length=1, max_length=255)
    collar_longitude: float | None = Field(default=None, ge=-180, le=180)
    collar_latitude: float | None = Field(default=None, ge=-90, le=90)
    collar_elevation_m: float | None = None
    total_depth_m: float | None = Field(default=None, gt=0)
    azimuth_degrees: float | None = Field(default=None, ge=0, le=360)
    dip_degrees: float | None = Field(default=None, ge=-90, le=90)
    metadata: dict[str, Any] | None = None


class DrillHoleUpdate(AnalyticalModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    collar_longitude: float | None = Field(default=None, ge=-180, le=180)
    collar_latitude: float | None = Field(default=None, ge=-90, le=90)
    collar_elevation_m: float | None = None
    total_depth_m: float | None = Field(default=None, gt=0)
    azimuth_degrees: float | None = Field(default=None, ge=0, le=360)
    dip_degrees: float | None = Field(default=None, ge=-90, le=90)
    metadata: dict[str, Any] | None = None


class DrillHoleRead(AnalyticalModel):
    id: str
    project_id: str
    name: str
    collar_longitude: float | None
    collar_latitude: float | None
    collar_elevation_m: float | None
    total_depth_m: float | None
    azimuth_degrees: float | None
    dip_degrees: float | None
    metadata: dict[str, Any] | None
    sample_count: int = 0


class SampleCreate(AnalyticalModel):
    depth_from_m: float | None = Field(default=None, ge=0)
    depth_to_m: float | None = Field(default=None, gt=0)
    grade_mn_percent: float | None = Field(default=None, ge=0, le=100)
    grade_fe_percent: float | None = Field(default=None, ge=0, le=100)
    grade_sio2_percent: float | None = Field(default=None, ge=0, le=100)
    grade_al2o3_percent: float | None = Field(default=None, ge=0, le=100)
    sample_type: str | None = Field(default=None, max_length=50)
    metadata: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_interval(self):
        if (self.depth_from_m is None) != (self.depth_to_m is None):
            raise ValueError("Both interval depths must be supplied together.")
        if self.depth_from_m is not None and self.depth_to_m <= self.depth_from_m:
            raise ValueError("depth_to_m must be greater than depth_from_m.")
        return self


class SampleUpdate(AnalyticalModel):
    depth_from_m: float | None = Field(default=None, ge=0)
    depth_to_m: float | None = Field(default=None, gt=0)
    grade_mn_percent: float | None = Field(default=None, ge=0, le=100)
    grade_fe_percent: float | None = Field(default=None, ge=0, le=100)
    grade_sio2_percent: float | None = Field(default=None, ge=0, le=100)
    grade_al2o3_percent: float | None = Field(default=None, ge=0, le=100)
    sample_type: str | None = Field(default=None, max_length=50)
    metadata: dict[str, Any] | None = None


class SampleRead(AnalyticalModel):
    id: str
    drill_hole_id: str
    depth_from_m: float | None
    depth_to_m: float | None
    grade_mn_percent: float | None
    grade_fe_percent: float | None
    grade_sio2_percent: float | None
    grade_al2o3_percent: float | None
    sample_type: str | None
    metadata: dict[str, Any] | None
