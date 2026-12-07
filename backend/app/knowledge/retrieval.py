"""Deterministic sparse feature-hash vectors and citation-grounded search."""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import DocumentChunk, KnowledgeDocument


VECTOR_DIMENSIONS = 512
TOKEN_PATTERN = re.compile(r"[\w]{2,}", re.UNICODE)


def embed_text(text: str) -> dict[int, float]:
    """Return a normalized sparse feature-hash vector without model downloads."""
    counts: dict[int, float] = {}
    tokens = [token.casefold() for token in TOKEN_PATTERN.findall(text)]
    for token in tokens:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "big") % VECTOR_DIMENSIONS
        counts[bucket] = counts.get(bucket, 0.0) + 1.0
    norm = math.sqrt(sum(value * value for value in counts.values()))
    if not norm:
        return {}
    return {bucket: value / norm for bucket, value in counts.items() if value}


def encode_embedding(vector: dict[int, float]) -> str:
    return json.dumps([[key, round(value, 8)] for key, value in sorted(vector.items())], separators=(",", ":"))


def decode_embedding(value: str | None) -> dict[int, float]:
    try:
        parsed = json.loads(value or "[]")
        if isinstance(parsed, dict):
            parsed = parsed.get("embedding", [])
        return {int(key): float(weight) for key, weight in parsed}
    except (TypeError, ValueError):
        return {}


async def search_document_chunks(db: AsyncSession, project_id: str, query: str,
                                *, limit: int = 5) -> list[dict[str, Any]]:
    query_vector = embed_text(query)
    if not query_vector:
        return []
    rows = (await db.execute(
        select(DocumentChunk, KnowledgeDocument)
        .join(KnowledgeDocument, KnowledgeDocument.id == DocumentChunk.document_id)
        .where(KnowledgeDocument.project_id == project_id, KnowledgeDocument.status == "indexed")
    )).all()
    results = []
    for chunk, document in rows:
        stored = decode_embedding(chunk.extra_metadata)
        score = sum(value * stored.get(bucket, 0.0) for bucket, value in query_vector.items())
        if score <= 0:
            continue
        try:
            source_metadata = json.loads(document.extra_metadata or "{}")
        except (ValueError, TypeError):
            source_metadata = {}
        results.append({
            "document_id": document.id,
            "document_name": document.name,
            "page_number": chunk.page_number,
            "passage": chunk.content or "",
            "chunk_id": chunk.id,
            "source_metadata": source_metadata,
            "relevance_score": round(score, 6),
        })
    results.sort(key=lambda item: (-item["relevance_score"], item["document_name"], item["chunk_id"]))
    return results[:limit]
