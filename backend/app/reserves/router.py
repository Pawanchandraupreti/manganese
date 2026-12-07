"""Drill-hole and sample CRUD endpoints for project geological evidence."""

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.models.models import DrillHole, GeologicalSample, ReserveAssessment, User
from app.projects.access import require_project_access
from app.reserves.assessment_schemas import ReserveAssessmentCreate, ReserveAssessmentRead
from app.reserves.api_schemas import (
    DrillHoleCreate, DrillHoleRead, DrillHoleUpdate, SampleCreate, SampleRead, SampleUpdate,
)


router = APIRouter(prefix="/api/v1", tags=["geological-evidence"])
assessment_router = APIRouter(prefix="/api/v1", tags=["reserve-assessments"])

_HOLE_FIELDS = {
    "collar_longitude": "collar_lon", "collar_latitude": "collar_lat",
    "collar_elevation_m": "collar_elevation", "total_depth_m": "total_depth",
    "azimuth_degrees": "azimuth", "dip_degrees": "dip",
}
_SAMPLE_FIELDS = {
    "depth_from_m": "depth_from", "depth_to_m": "depth_to",
    "grade_mn_percent": "grade_mn", "grade_fe_percent": "grade_fe",
    "grade_sio2_percent": "grade_sio2", "grade_al2o3_percent": "grade_al2o3",
    "sample_type": "sample_type",
}


@router.post("/projects/{project_id}/drill-holes", response_model=DrillHoleRead,
             status_code=status.HTTP_201_CREATED)
async def create_drill_hole(project_id: str, body: DrillHoleCreate,
                            current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id, write=True)
    _validate_name(body.name, "Drill-hole name")
    if (body.collar_longitude is None) != (body.collar_latitude is None):
        raise HTTPException(status_code=422, detail="Both collar longitude and latitude must be supplied together.")
    values = {column: getattr(body, field) for field, column in _HOLE_FIELDS.items()}
    hole = DrillHole(project_id=project_id, name=body.name.strip(), **values,
                     extra_metadata=_json_or_none(body.metadata))
    db.add(hole)
    await db.commit()
    await db.refresh(hole)
    return _drill_hole_read(hole, 0)


@router.get("/projects/{project_id}/drill-holes", response_model=list[DrillHoleRead])
async def list_drill_holes(project_id: str, current_user: User = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    holes = (await db.execute(select(DrillHole).where(DrillHole.project_id == project_id)
                              .order_by(DrillHole.name))).scalars().all()
    result = []
    for hole in holes:
        count = int((await db.execute(select(func.count()).select_from(GeologicalSample)
                                      .where(GeologicalSample.drill_hole_id == hole.id))).scalar_one())
        result.append(_drill_hole_read(hole, count))
    return result


@router.get("/drill-holes/{drill_hole_id}", response_model=DrillHoleRead)
async def get_drill_hole(drill_hole_id: str, current_user: User = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)):
    hole = await _get_hole(db, drill_hole_id)
    await require_project_access(db, hole.project_id, current_user.id)
    count = int((await db.execute(select(func.count()).select_from(GeologicalSample)
                                  .where(GeologicalSample.drill_hole_id == hole.id))).scalar_one())
    return _drill_hole_read(hole, count)


@router.patch("/drill-holes/{drill_hole_id}", response_model=DrillHoleRead)
async def update_drill_hole(drill_hole_id: str, body: DrillHoleUpdate,
                            current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    hole = await _get_hole(db, drill_hole_id)
    await require_project_access(db, hole.project_id, current_user.id, write=True)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        _validate_name(changes["name"], "Drill-hole name")
        hole.name = changes.pop("name").strip()
    if "metadata" in changes:
        hole.extra_metadata = _json_or_none(changes.pop("metadata"))
    merged_lon = changes.get("collar_longitude", hole.collar_lon)
    merged_lat = changes.get("collar_latitude", hole.collar_lat)
    if (merged_lon is None) != (merged_lat is None):
        raise HTTPException(status_code=422, detail="Collar longitude and latitude must both be present or absent.")
    for field, value in changes.items():
        setattr(hole, _HOLE_FIELDS[field], value)
    await db.commit()
    await db.refresh(hole)
    count = int((await db.execute(select(func.count()).select_from(GeologicalSample)
                                  .where(GeologicalSample.drill_hole_id == hole.id))).scalar_one())
    return _drill_hole_read(hole, count)


@router.delete("/drill-holes/{drill_hole_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_drill_hole(drill_hole_id: str, current_user: User = Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)):
    hole = await _get_hole(db, drill_hole_id)
    await require_project_access(db, hole.project_id, current_user.id, write=True)
    samples = await db.execute(select(GeologicalSample.id).where(GeologicalSample.drill_hole_id == hole.id).limit(1))
    if samples.first() is not None:
        raise HTTPException(status_code=409, detail="Delete the drill-hole samples before deleting the collar.")
    await db.delete(hole)
    await db.commit()


@router.post("/drill-holes/{drill_hole_id}/samples", response_model=SampleRead,
             status_code=status.HTTP_201_CREATED)
async def create_sample(drill_hole_id: str, body: SampleCreate,
                        current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    hole = await _get_hole(db, drill_hole_id)
    await require_project_access(db, hole.project_id, current_user.id, write=True)
    if hole.total_depth is not None and body.depth_to_m is not None and body.depth_to_m > hole.total_depth:
        raise HTTPException(status_code=422, detail="Sample interval exceeds the drill-hole total depth.")
    sample = GeologicalSample(drill_hole_id=hole.id, **_sample_values(body),
                              extra_metadata=_json_or_none(body.metadata))
    db.add(sample)
    await db.commit()
    await db.refresh(sample)
    return _sample_read(sample)


@router.get("/drill-holes/{drill_hole_id}/samples", response_model=list[SampleRead])
async def list_samples(drill_hole_id: str, current_user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    hole = await _get_hole(db, drill_hole_id)
    await require_project_access(db, hole.project_id, current_user.id)
    samples = (await db.execute(select(GeologicalSample).where(GeologicalSample.drill_hole_id == hole.id)
                                .order_by(GeologicalSample.depth_from, GeologicalSample.id))).scalars().all()
    return [_sample_read(sample) for sample in samples]


@router.get("/samples/{sample_id}", response_model=SampleRead)
async def get_sample(sample_id: str, current_user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)):
    sample = await _get_sample(db, sample_id)
    hole = await _get_hole(db, sample.drill_hole_id)
    await require_project_access(db, hole.project_id, current_user.id)
    return _sample_read(sample)


@router.patch("/samples/{sample_id}", response_model=SampleRead)
async def update_sample(sample_id: str, body: SampleUpdate,
                        current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    sample = await _get_sample(db, sample_id)
    hole = await _get_hole(db, sample.drill_hole_id)
    await require_project_access(db, hole.project_id, current_user.id, write=True)
    changes = body.model_dump(exclude_unset=True)
    depth_from = changes.get("depth_from_m", sample.depth_from)
    depth_to = changes.get("depth_to_m", sample.depth_to)
    if (depth_from is None) != (depth_to is None) or (depth_from is not None and depth_to <= depth_from):
        raise HTTPException(status_code=422, detail="Sample interval requires both depths and depth_to greater than depth_from.")
    if hole.total_depth is not None and depth_to is not None and depth_to > hole.total_depth:
        raise HTTPException(status_code=422, detail="Sample interval exceeds the drill-hole total depth.")
    if "metadata" in changes:
        sample.extra_metadata = _json_or_none(changes.pop("metadata"))
    for field, value in changes.items():
        setattr(sample, _SAMPLE_FIELDS[field], value)
    await db.commit()
    await db.refresh(sample)
    return _sample_read(sample)


@router.delete("/samples/{sample_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_sample(sample_id: str, current_user: User = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)):
    sample = await _get_sample(db, sample_id)
    hole = await _get_hole(db, sample.drill_hole_id)
    await require_project_access(db, hole.project_id, current_user.id, write=True)
    await db.delete(sample)
    await db.commit()


async def _get_hole(db: AsyncSession, hole_id: str) -> DrillHole:
    hole = await db.get(DrillHole, hole_id)
    if hole is None:
        raise HTTPException(status_code=404, detail="Drill hole not found")
    return hole


async def _get_sample(db: AsyncSession, sample_id: str) -> GeologicalSample:
    sample = await db.get(GeologicalSample, sample_id)
    if sample is None:
        raise HTTPException(status_code=404, detail="Sample not found")
    return sample


def _validate_name(value: str | None, label: str) -> None:
    if value is None or not value.strip():
        raise HTTPException(status_code=422, detail=f"{label} cannot be blank")


def _json_or_none(value) -> str | None:
    return json.dumps(value, ensure_ascii=False) if value is not None else None


def _metadata(value: str | None):
    try:
        return json.loads(value) if value else None
    except (TypeError, ValueError):
        return None


def _drill_hole_read(hole: DrillHole, sample_count: int) -> DrillHoleRead:
    return DrillHoleRead(id=hole.id, project_id=hole.project_id, name=hole.name,
                         collar_longitude=hole.collar_lon, collar_latitude=hole.collar_lat,
                         collar_elevation_m=hole.collar_elevation, total_depth_m=hole.total_depth,
                         azimuth_degrees=hole.azimuth, dip_degrees=hole.dip,
                         metadata=_metadata(hole.extra_metadata), sample_count=sample_count)


def _sample_values(body: SampleCreate) -> dict:
    values = body.model_dump(exclude={"metadata"})
    return {_SAMPLE_FIELDS[field]: value for field, value in values.items()}


def _sample_read(sample: GeologicalSample) -> SampleRead:
    return SampleRead(id=sample.id, drill_hole_id=sample.drill_hole_id,
                      depth_from_m=sample.depth_from, depth_to_m=sample.depth_to,
                      grade_mn_percent=sample.grade_mn, grade_fe_percent=sample.grade_fe,
                      grade_sio2_percent=sample.grade_sio2, grade_al2o3_percent=sample.grade_al2o3,
                      sample_type=sample.sample_type, metadata=_metadata(sample.extra_metadata))


@assessment_router.get("/projects/{project_id}/reserve-assessments", response_model=list[ReserveAssessmentRead])
async def list_reserve_assessments(project_id: str, current_user: User = Depends(get_current_user),
                                   db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(ReserveAssessment).where(
        ReserveAssessment.project_id == project_id
    ).order_by(ReserveAssessment.created_at.desc()))).scalars().all()
    return [_assessment_read(row) for row in rows]


@assessment_router.post("/projects/{project_id}/reserve-assessments", response_model=ReserveAssessmentRead,
                        status_code=status.HTTP_201_CREATED)
async def create_reserve_assessment(project_id: str, body: ReserveAssessmentCreate,
                                    current_user: User = Depends(get_current_user),
                                    db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id, write=True)
    result = body.resource_estimate
    if result.get("classification") != "Unclassified calculation; scenarios are not certified resources or reserves":
        raise HTTPException(status_code=422, detail="Only explicitly unclassified, calculated scenarios can be saved.")
    if not isinstance(result.get("estimates"), dict) or set(result["estimates"]) != {"low", "base", "high"}:
        raise HTTPException(status_code=422, detail="A complete low, base, and high estimate is required.")
    assessment = ReserveAssessment(
        project_id=project_id, methodology=body.methodology, evidence_summary=body.evidence_summary,
        confidence_score=body.confidence_score,
        resource_estimate=json.dumps(result, ensure_ascii=False, allow_nan=False),
        assumptions=json.dumps(body.assumptions, ensure_ascii=False, allow_nan=False),
        status="unclassified_scenario",
    )
    db.add(assessment)
    await db.commit()
    await db.refresh(assessment)
    return _assessment_read(assessment)


@assessment_router.delete("/reserve-assessments/{assessment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_reserve_assessment(assessment_id: str, current_user: User = Depends(get_current_user),
                                    db: AsyncSession = Depends(get_db)):
    assessment = await db.get(ReserveAssessment, assessment_id)
    if assessment is None:
        raise HTTPException(status_code=404, detail="Reserve assessment not found")
    await require_project_access(db, assessment.project_id, current_user.id, write=True)
    await db.delete(assessment)
    await db.commit()


def _assessment_read(row: ReserveAssessment) -> ReserveAssessmentRead:
    def load(value: str | None) -> Any:
        try:
            return json.loads(value) if value else None
        except (TypeError, ValueError):
            return None
    return ReserveAssessmentRead(
        id=row.id, project_id=row.project_id, methodology=row.methodology,
        evidence_summary=row.evidence_summary, confidence_score=row.confidence_score,
        resource_estimate=load(row.resource_estimate), assumptions=load(row.assumptions),
        status=row.status, created_at=row.created_at,
    )
