"""Project memory persistence and relevance retrieval for API and agent use."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.knowledge.retrieval import embed_text
from app.models.models import ProjectMemory


async def retrieve_relevant_memories(db: AsyncSession, project_id: str, query: str,
                                    *, limit: int = 10) -> list[dict]:
    """Retrieve only this project's memories, ranked by deterministic token vectors."""
    query_vector = embed_text(query)
    if not query_vector:
        return []
    rows = (await db.execute(select(ProjectMemory).where(ProjectMemory.project_id == project_id))).scalars().all()
    scored = []
    for memory in rows:
        vector = embed_text(f"{memory.memory_type} {memory.key} {memory.value or ''}")
        score = sum(value * vector.get(bucket, 0.0) for bucket, value in query_vector.items())
        if score > 0:
            scored.append((score, memory))
    scored.sort(key=lambda entry: (-entry[0], entry[1].created_at, entry[1].id))
    return [{"id": memory.id, "memory_type": memory.memory_type, "key": memory.key,
             "value": memory.value, "source": memory.source, "agent_type": memory.agent_type,
             "created_at": memory.created_at.isoformat(), "relevance_score": round(score, 6)}
            for score, memory in scored[:limit]]
