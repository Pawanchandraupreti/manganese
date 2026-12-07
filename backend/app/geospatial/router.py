"""Mining-area and spatial-layer CRUD plus deterministic spatial analysis API."""

import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.geospatial_agent import GeospatialAgent
from app.auth.dependencies import get_current_user
from app.database import get_db
from app.geospatial.api_schemas import (
    GeospatialAnalysisRequest, MiningAreaCreate, MiningAreaRead, MiningAreaUpdate,
    SpatialLayerCreate, SpatialLayerRead, SpatialLayerUpdate,
)
from app.geospatial.tools import geojson_quality, polygon_area
from app.models.models import MiningArea, SpatialLayer, User
from app.projects.access import require_project_access


router = APIRouter(prefix="/api/v1", tags=["geospatial"])


@router.post("/projects/{project_id}/mining-areas", response_model=MiningAreaRead,
             status_code=status.HTTP_201_CREATED)
async def create_mining_area(project_id: str, body: MiningAreaCreate,
                             current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id, write=True)
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Mining area name cannot be blank")
    area_sq_km = _polygon_area_sq_km(body.boundary_geojson)
    area = MiningArea(project_id=project_id, name=name,
                      boundary_geojson=json.dumps(body.boundary_geojson, ensure_ascii=False),
                      area_sq_km=area_sq_km,
                      extra_metadata=json.dumps(body.metadata, ensure_ascii=False) if body.metadata is not None else None)
    db.add(area)
    await db.commit()
    await db.refresh(area)
    return _mining_area_read(area)


@router.get("/projects/{project_id}/mining-areas", response_model=list[MiningAreaRead])
async def list_mining_areas(project_id: str, current_user: User = Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    areas = (await db.execute(select(MiningArea).where(MiningArea.project_id == project_id)
                              .order_by(MiningArea.name))).scalars().all()
    return [_mining_area_read(area) for area in areas]


@router.get("/mining-areas/{area_id}", response_model=MiningAreaRead)
async def get_mining_area(area_id: str, current_user: User = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    area = await _get_area(db, area_id)
    await require_project_access(db, area.project_id, current_user.id)
    return _mining_area_read(area)


@router.patch("/mining-areas/{area_id}", response_model=MiningAreaRead)
async def update_mining_area(area_id: str, body: MiningAreaUpdate,
                             current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    area = await _get_area(db, area_id)
    await require_project_access(db, area.project_id, current_user.id, write=True)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        if changes["name"] is None or not changes["name"].strip():
            raise HTTPException(status_code=422, detail="Mining area name cannot be blank")
        area.name = changes["name"].strip()
    if "boundary_geojson" in changes:
        boundary = changes["boundary_geojson"]
        area.boundary_geojson = json.dumps(boundary, ensure_ascii=False) if boundary is not None else None
        area.area_sq_km = _polygon_area_sq_km(boundary) if boundary is not None else None
    if "metadata" in changes:
        area.extra_metadata = json.dumps(changes["metadata"], ensure_ascii=False) if changes["metadata"] is not None else None
    await db.commit()
    await db.refresh(area)
    return _mining_area_read(area)


@router.delete("/mining-areas/{area_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mining_area(area_id: str, current_user: User = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)):
    area = await _get_area(db, area_id)
    await require_project_access(db, area.project_id, current_user.id, write=True)
    await db.delete(area)
    await db.commit()


@router.post("/projects/{project_id}/spatial-layers", response_model=SpatialLayerRead,
             status_code=status.HTTP_201_CREATED)
async def create_spatial_layer(project_id: str, body: SpatialLayerCreate,
                               current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id, write=True)
    _validate_geojson(body.geojson)
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Layer name cannot be blank")
    layer = SpatialLayer(project_id=project_id, name=name, layer_type=body.layer_type,
                         geojson=json.dumps(body.geojson, ensure_ascii=False),
                         style=json.dumps(body.style, ensure_ascii=False) if body.style is not None else None,
                         visible=body.visible, order=body.order)
    db.add(layer)
    await db.commit()
    await db.refresh(layer)
    return _spatial_layer_read(layer)


@router.get("/projects/{project_id}/spatial-layers", response_model=list[SpatialLayerRead])
async def list_spatial_layers(project_id: str, current_user: User = Depends(get_current_user),
                              db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(SpatialLayer).where(SpatialLayer.project_id == project_id)
                             .order_by(SpatialLayer.order, SpatialLayer.name))).scalars().all()
    return [_spatial_layer_read(layer) for layer in rows]


@router.get("/spatial-layers/{layer_id}", response_model=SpatialLayerRead)
async def get_spatial_layer(layer_id: str, current_user: User = Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)):
    layer = await _get_layer(db, layer_id)
    await require_project_access(db, layer.project_id, current_user.id)
    return _spatial_layer_read(layer)


@router.patch("/spatial-layers/{layer_id}", response_model=SpatialLayerRead)
async def update_spatial_layer(layer_id: str, body: SpatialLayerUpdate,
                               current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    layer = await _get_layer(db, layer_id)
    await require_project_access(db, layer.project_id, current_user.id, write=True)
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if key == "name":
            if value is None or not value.strip():
                raise HTTPException(status_code=422, detail="Layer name cannot be blank")
            layer.name = value.strip()
        elif key == "geojson":
            if value is None:
                raise HTTPException(status_code=422, detail="Spatial layer geometry cannot be cleared")
            _validate_geojson(value)
            layer.geojson = json.dumps(value, ensure_ascii=False)
        elif key == "style":
            layer.style = json.dumps(value, ensure_ascii=False) if value is not None else None
        else:
            setattr(layer, key, value)
    await db.commit()
    await db.refresh(layer)
    return _spatial_layer_read(layer)


@router.delete("/spatial-layers/{layer_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_spatial_layer(layer_id: str, current_user: User = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    layer = await _get_layer(db, layer_id)
    await require_project_access(db, layer.project_id, current_user.id, write=True)
    await db.delete(layer)
    await db.commit()


@router.post("/projects/{project_id}/geospatial/analyze")
async def analyze_geospatial(project_id: str, body: GeospatialAnalysisRequest,
                             current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    result = await GeospatialAgent().run(body)
    if result.status == "failed":
        raise HTTPException(status_code=422, detail="Geospatial analysis request could not be processed")
    return result.model_dump(mode="json")


def _validate_geojson(value: dict) -> None:
    result = geojson_quality(value)
    if not result.valid:
        raise HTTPException(status_code=422, detail={"message": "Invalid GeoJSON", "issues": result.issues})


def _polygon_area_sq_km(value: dict) -> float:
    _validate_geojson(value)
    quality = geojson_quality(value)
    if not quality.geometry_types or set(quality.geometry_types) - {"Polygon", "MultiPolygon"}:
        raise HTTPException(status_code=422, detail="Mining area boundary must contain only polygons.")
    try:
        return polygon_area(value).area_km2
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _get_area(db: AsyncSession, area_id: str) -> MiningArea:
    area = await db.get(MiningArea, area_id)
    if area is None:
        raise HTTPException(status_code=404, detail="Mining area not found")
    return area


async def _get_layer(db: AsyncSession, layer_id: str) -> SpatialLayer:
    layer = await db.get(SpatialLayer, layer_id)
    if layer is None:
        raise HTTPException(status_code=404, detail="Spatial layer not found")
    return layer


def _json_or_none(value: str | None):
    try:
        return json.loads(value) if value is not None else None
    except (ValueError, TypeError):
        return None


def _mining_area_read(area: MiningArea) -> MiningAreaRead:
    return MiningAreaRead(id=area.id, project_id=area.project_id, name=area.name,
                          boundary_geojson=_json_or_none(area.boundary_geojson), area_sq_km=area.area_sq_km,
                          metadata=_json_or_none(area.extra_metadata))


def _spatial_layer_read(layer: SpatialLayer) -> SpatialLayerRead:
    return SpatialLayerRead(id=layer.id, project_id=layer.project_id, name=layer.name,
                            layer_type=layer.layer_type, geojson=_json_or_none(layer.geojson) or {},
                            style=_json_or_none(layer.style), visible=layer.visible, order=layer.order)
