"""Authenticated CRUD and retrieval APIs for persistent project memory."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.knowledge.schemas import MEMORY_TYPES, MemoryCreate, MemoryRead, MemoryUpdate
from app.memory.service import retrieve_relevant_memories
from app.models.models import ProjectMemory, User
from app.projects.access import require_project_access


router = APIRouter(prefix="/api/v1", tags=["project-memory"])


@router.post("/projects/{project_id}/memories", response_model=MemoryRead,
             status_code=status.HTTP_201_CREATED)
async def create_memory(project_id: str, body: MemoryCreate,
                        current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id, write=True)
    if not body.key or not body.value:
        raise HTTPException(status_code=422, detail="Memory key and value cannot be blank.")
    memory = ProjectMemory(project_id=project_id, memory_type=body.memory_type,
                           key=body.key, value=body.value,
                           source=body.source or f"user:{current_user.id}", agent_type=body.agent_type)
    db.add(memory)
    await db.commit()
    await db.refresh(memory)
    return _memory_read(memory)


@router.get("/projects/{project_id}/memories", response_model=list[MemoryRead])
async def list_memories(project_id: str, memory_type: str | None = Query(default=None),
                        current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    query = select(ProjectMemory).where(ProjectMemory.project_id == project_id)
    if memory_type is not None:
        if memory_type not in MEMORY_TYPES:
            raise HTTPException(status_code=422, detail="Unsupported memory category.")
        query = query.where(ProjectMemory.memory_type == memory_type)
    rows = (await db.execute(query.order_by(ProjectMemory.created_at.desc()))).scalars().all()
    return [_memory_read(row) for row in rows]


@router.get("/projects/{project_id}/memories/relevant", response_model=list[MemoryRead])
async def get_relevant_memories(project_id: str, query: str = Query(min_length=1, max_length=4000),
                                limit: int = Query(default=10, ge=1, le=50),
                                current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    if not query.strip():
        raise HTTPException(status_code=422, detail="Memory search query cannot be blank.")
    rows = await retrieve_relevant_memories(db, project_id, query, limit=limit)
    return [MemoryRead(project_id=project_id, **row) for row in rows]


@router.get("/memories/{memory_id}", response_model=MemoryRead)
async def get_memory(memory_id: str, current_user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)):
    memory = await _get_memory(db, memory_id)
    await require_project_access(db, memory.project_id, current_user.id)
    return _memory_read(memory)


@router.patch("/memories/{memory_id}", response_model=MemoryRead)
async def update_memory(memory_id: str, body: MemoryUpdate,
                        current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    memory = await _get_memory(db, memory_id)
    await require_project_access(db, memory.project_id, current_user.id, write=True)
    changes = body.model_dump(exclude_unset=True)
    if any(key in changes and not changes[key] for key in ("key", "value")):
        raise HTTPException(status_code=422, detail="Memory key and value cannot be blank.")
    if changes.get("source", "not-provided") is None:
        changes["source"] = f"user:{current_user.id}"
    for key, value in changes.items():
        setattr(memory, key, value)
    await db.commit()
    await db.refresh(memory)
    return _memory_read(memory)


@router.delete("/memories/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory(memory_id: str, current_user: User = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)):
    memory = await _get_memory(db, memory_id)
    await require_project_access(db, memory.project_id, current_user.id, write=True)
    await db.delete(memory)
    await db.commit()


async def _get_memory(db: AsyncSession, memory_id: str) -> ProjectMemory:
    memory = await db.get(ProjectMemory, memory_id)
    if memory is None:
        raise HTTPException(status_code=404, detail="Project memory not found")
    return memory


def _memory_read(memory: ProjectMemory) -> MemoryRead:
    return MemoryRead(id=memory.id, project_id=memory.project_id, memory_type=memory.memory_type,
                      key=memory.key, value=memory.value, source=memory.source,
                      agent_type=memory.agent_type, created_at=memory.created_at)
