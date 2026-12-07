"""Authenticated project CRUD and persisted project summary endpoints."""

import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.models.models import (
    AgentTask, Dataset, DrillHole, GeologicalFormation, GeologicalSample, KnowledgeDocument,
    MiningArea, Project, ProjectMember, ProjectMemory, ProductionScenario, Report,
    ReserveAssessment, SpatialLayer, User, WorkflowExecution,
)
from app.projects.access import require_project_access
from app.projects.schemas import ProjectCreate, ProjectRead, ProjectSummary, ProjectUpdate


router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, current_user: User = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)):
    project = Project(owner_id=current_user.id, name=body.name.strip(), description=body.description,
                      config=json.dumps(body.config, ensure_ascii=False) if body.config is not None else None)
    if not project.name:
        raise HTTPException(status_code=422, detail="Project name cannot be blank")
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return _project_read(project, "owner")


@router.get("", response_model=list[ProjectRead])
async def list_projects(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(Project, ProjectMember.role)
        .outerjoin(ProjectMember, ProjectMember.project_id == Project.id)
        .where(or_(Project.owner_id == current_user.id, ProjectMember.user_id == current_user.id))
        .distinct()
        .order_by(Project.updated_at.desc())
    )).all()
    return [_project_read(project, "owner" if project.owner_id == current_user.id else role or "viewer")
            for project, role in rows]


@router.get("/{project_id}/summary", response_model=ProjectSummary)
async def project_summary(project_id: str, current_user: User = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    project = await require_project_access(db, project_id, current_user.id)
    values = {}
    for key, model in (("mining_areas", MiningArea), ("datasets", Dataset), ("drill_holes", DrillHole),
                       ("geological_samples", GeologicalSample), ("spatial_layers", SpatialLayer)):
        query = select(func.count()).select_from(model)
        if model is GeologicalSample:
            query = query.join(DrillHole, GeologicalSample.drill_hole_id == DrillHole.id).where(
                DrillHole.project_id == project_id
            )
        else:
            query = query.where(model.project_id == project_id)
        values[key] = int((await db.execute(query)).scalar_one())
    role = await _membership_role(db, project, current_user.id)
    return ProjectSummary(project=_project_read(project, role), **values)


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(project_id: str, current_user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    project = await require_project_access(db, project_id, current_user.id)
    return _project_read(project, await _membership_role(db, project, current_user.id))


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(project_id: str, body: ProjectUpdate,
                         current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    project = await require_project_access(db, project_id, current_user.id, write=True)
    for field, value in body.model_dump(exclude_unset=True).items():
        if field in {"name", "status"} and value is None:
            raise HTTPException(status_code=422, detail=f"Project {field} cannot be null")
        if field == "config":
            project.config = json.dumps(value, ensure_ascii=False) if value is not None else None
        elif field == "name":
            value = value.strip()
            if not value:
                raise HTTPException(status_code=422, detail="Project name cannot be blank")
            project.name = value
        else:
            setattr(project, field, value)
    await db.commit()
    await db.refresh(project)
    return _project_read(project, await _membership_role(db, project, current_user.id))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: str, current_user: User = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)):
    project = await require_project_access(db, project_id, current_user.id, write=True)
    if project.owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the project owner can delete a project")
    related_models = (ProjectMember, MiningArea, Dataset, GeologicalFormation, DrillHole, SpatialLayer,
                      ReserveAssessment, ProductionScenario, WorkflowExecution, KnowledgeDocument,
                      ProjectMemory, Report)
    for model in related_models:
        resource_query = select(model.id).where(model.project_id == project_id).limit(1)
        if (await db.execute(resource_query)).first() is not None:
            raise HTTPException(status_code=409, detail="Delete or archive the project's related records before deleting it")
    await db.delete(project)
    await db.commit()


async def _membership_role(db: AsyncSession, project: Project, user_id: str) -> str:
    if project.owner_id == user_id:
        return "owner"
    member = (await db.execute(select(ProjectMember).where(
        ProjectMember.project_id == project.id, ProjectMember.user_id == user_id
    ))).scalars().first()
    return member.role if member else "viewer"


def _project_read(project: Project, role: str) -> ProjectRead:
    try:
        config = json.loads(project.config) if project.config else None
    except (TypeError, ValueError):
        config = None
    return ProjectRead(id=project.id, name=project.name, description=project.description,
                       owner_id=project.owner_id, status=project.status, config=config,
                       membership_role=role, created_at=project.created_at, updated_at=project.updated_at)
