"""Authenticated CRUD and deterministic calculations for production scenarios."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.models.models import ProductionScenario, User
from app.production.schemas import ScenarioCompareRequest, ScenarioCreate, ScenarioUpdate, ProductionScenarioRead
from app.production.tools import ScenarioInput, compare_scenarios
from app.projects.access import require_project_access


router = APIRouter(prefix="/api/v1", tags=["production"])
SCENARIO_FORMULAS = [
    "effective_capacity_t_per_year = nominal_capacity_t_per_year * availability_fraction * utilization_fraction",
    "mine_life_years = ore_resource_tonnes / effective_capacity_t_per_year",
    "annual_recovered_mn_tonnes = effective_capacity_t_per_year * grade_fraction * recovery_fraction",
]


@router.post("/projects/{project_id}/production/scenarios", response_model=ProductionScenarioRead,
             status_code=status.HTTP_201_CREATED)
async def create_scenario(project_id: str, body: ScenarioCreate,
                          current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id, write=True)
    parameters = _parameters(body)
    scenario = ProductionScenario(
        project_id=project_id, name=body.name.strip(), description=body.description,
        parameters=json.dumps(parameters, allow_nan=False), results=None, status="draft",
    )
    db.add(scenario)
    await db.commit()
    await db.refresh(scenario)
    return _read(scenario)


@router.get("/projects/{project_id}/production/scenarios", response_model=list[ProductionScenarioRead])
async def list_scenarios(project_id: str, current_user: User = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(ProductionScenario).where(
        ProductionScenario.project_id == project_id
    ).order_by(ProductionScenario.created_at.desc()))).scalars().all()
    return [_read(row) for row in rows]


@router.get("/production/scenarios/{scenario_id}", response_model=ProductionScenarioRead)
async def get_scenario(scenario_id: str, current_user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    row = await _get_scenario(db, scenario_id)
    await require_project_access(db, row.project_id, current_user.id)
    return _read(row)


@router.patch("/production/scenarios/{scenario_id}", response_model=ProductionScenarioRead)
async def update_scenario(scenario_id: str, body: ScenarioUpdate,
                          current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    row = await _get_scenario(db, scenario_id)
    await require_project_access(db, row.project_id, current_user.id, write=True)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        if changes["name"] is None:
            raise HTTPException(status_code=422, detail="Scenario name cannot be null.")
        changes["name"] = changes["name"].strip()
    parameter_keys = set(ScenarioInput.model_fields) - {"name"}
    if any(key in changes and changes[key] is None for key in parameter_keys):
        raise HTTPException(status_code=422, detail="Scenario calculation inputs cannot be null.")
    parameters = _parameters_from_row(row)
    for field, value in changes.items():
        if field in parameter_keys:
            parameters[field] = value
        elif field == "name":
            parameters["name"] = value
            row.name = value
        elif field == "description":
            row.description = value
    if set(changes) & (parameter_keys | {"name"}):
        row.parameters = json.dumps(parameters, allow_nan=False)
        row.results = None
        row.status = "draft"
    await db.commit()
    await db.refresh(row)
    return _read(row)


@router.post("/production/scenarios/{scenario_id}/calculate", response_model=ProductionScenarioRead)
async def calculate_scenario(scenario_id: str, current_user: User = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)):
    row = await _get_scenario(db, scenario_id)
    await require_project_access(db, row.project_id, current_user.id, write=True)
    try:
        result = compare_scenarios([ScenarioInput.model_validate(_parameters_from_row(row))]).scenarios[0]
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="Stored scenario inputs are invalid; update the scenario first.") from exc
    provenance = {
        "result_kind": "calculated",
        "method": "Deterministic availability, utilization, grade, and recovery scenario",
        "formulas": SCENARIO_FORMULAS,
        "input_units": {"ore_resource_tonnes": "t ore", "nominal_capacity_t_per_year": "t ore/year",
                        "ore_grade_mn_percent": "% Mn by mass", "recovery_percent": "%",
                        "availability_percent": "%", "utilization_percent": "%"},
        "output_units": {"effective_capacity_t_per_year": "t ore/year", "mine_life_years": "years",
                         "annual_recovered_mn_tonnes_at_steady_state": "t Mn/year"},
        "assumptions": ["Resource and throughput use the same ore-tonne basis.",
                        "Grade and recovery are constant at steady state.",
                        "This is a planning scenario, not a reserve classification."],
        "inputs": _parameters_from_row(row),
    }
    row.results = json.dumps({"result": result.model_dump(mode="json"), "provenance": provenance},
                             ensure_ascii=False, allow_nan=False)
    row.status = "calculated"
    await db.commit()
    await db.refresh(row)
    return _read(row)


@router.post("/projects/{project_id}/production/scenarios/compare")
async def compare_project_scenarios(project_id: str, body: ScenarioCompareRequest,
                                    current_user: User = Depends(get_current_user),
                                    db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    try:
        result = compare_scenarios(body.scenarios)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"project_id": project_id, "results": result.model_dump(mode="json"),
            "provenance": {"result_kind": "calculated", "formulas": SCENARIO_FORMULAS,
                           "assumptions": ["Scenarios are independent and use supplied values.",
                                           "No scenario is a certified reserve or operating forecast."],
                           "inputs": [item.model_dump(mode="json") for item in body.scenarios]}}


@router.delete("/production/scenarios/{scenario_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_scenario(scenario_id: str, current_user: User = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    row = await _get_scenario(db, scenario_id)
    await require_project_access(db, row.project_id, current_user.id, write=True)
    await db.delete(row)
    await db.commit()


async def _get_scenario(db: AsyncSession, scenario_id: str) -> ProductionScenario:
    row = await db.get(ProductionScenario, scenario_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Production scenario not found")
    return row


def _parameters(body: ScenarioCreate) -> dict:
    values = body.model_dump(include=set(ScenarioInput.model_fields))
    values["name"] = body.name.strip()
    return values


def _parameters_from_row(row: ProductionScenario) -> dict:
    try:
        value = json.loads(row.parameters or "{}")
    except (TypeError, ValueError):
        value = {}
    return value if isinstance(value, dict) else {}


def _read(row: ProductionScenario) -> ProductionScenarioRead:
    parameters = _parameters_from_row(row)
    try:
        results = json.loads(row.results) if row.results else None
    except (TypeError, ValueError):
        results = None
    return ProductionScenarioRead(
        id=row.id, project_id=row.project_id, name=row.name, description=row.description,
        parameters=parameters, results=results, status=row.status, created_at=row.created_at,
    )
