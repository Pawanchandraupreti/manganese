"""Shared project membership authorization for domain routers."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Project, ProjectMember


async def require_project_access(db: AsyncSession, project_id: str, user_id: str,
                                 *, write: bool = False) -> Project:
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.owner_id == user_id:
        return project
    member = (await db.execute(select(ProjectMember).where(
        ProjectMember.project_id == project_id,
        ProjectMember.user_id == user_id,
    ))).scalars().first()
    if member is None:
        raise HTTPException(status_code=403, detail="Project access denied")
    if write and member.role not in {"owner", "editor"}:
        raise HTTPException(status_code=403, detail="Project write access required")
    return project
