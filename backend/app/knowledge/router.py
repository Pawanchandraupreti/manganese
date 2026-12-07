"""Authenticated document ingestion, retrieval, and citation APIs."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path, PurePosixPath
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.config import settings
from app.database import async_session, get_db
from app.knowledge.parsers import DocumentParseError, extract_document
from app.knowledge.retrieval import embed_text, encode_embedding, search_document_chunks
from app.knowledge.schemas import KnowledgeDocumentRead, KnowledgeSearchRequest
from app.models.models import Citation, DocumentChunk, KnowledgeDocument, User
from app.projects.access import require_project_access


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["knowledge"])
SUPPORTED_DOCUMENTS = {".pdf", ".docx", ".txt", ".csv", ".md"}


class KnowledgeProcessingManager:
    """Own and recover asynchronous document indexing jobs."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task] = set()

    def schedule(self, document_id: str) -> None:
        task = asyncio.create_task(_process_document(document_id), name=f"knowledge:{document_id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def resume_processing(self) -> None:
        async with async_session() as db:
            ids = (await db.execute(select(KnowledgeDocument.id).where(
                KnowledgeDocument.status == "processing"
            ))).scalars().all()
        for document_id in ids:
            self.schedule(document_id)

    async def shutdown(self) -> None:
        if self._tasks:
            await asyncio.gather(*tuple(self._tasks), return_exceptions=True)


knowledge_processing_manager = KnowledgeProcessingManager()


@router.post("/projects/{project_id}/knowledge/documents", response_model=KnowledgeDocumentRead,
             status_code=status.HTTP_202_ACCEPTED)
async def upload_knowledge_document(project_id: str, file: UploadFile = File(...),
                                    name: str | None = Form(default=None),
                                    current_user: User = Depends(get_current_user),
                                    db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id, write=True)
    original_name = _safe_name(file.filename or "")
    extension = Path(original_name).suffix.lower()
    if extension not in SUPPORTED_DOCUMENTS:
        await file.close()
        raise HTTPException(status_code=415, detail="Supported documents are PDF, DOCX, TXT, CSV, and Markdown.")
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    if file.size is not None and file.size > max_bytes:
        await file.close()
        raise HTTPException(status_code=413, detail=f"File exceeds the {settings.max_upload_size_mb} MiB upload limit.")
    document_id = str(uuid4())
    folder = _document_folder(project_id, document_id)
    folder.mkdir(parents=True, exist_ok=False)
    original_path = folder / f"original{extension}"
    file_size = 0
    try:
        with original_path.open("wb") as target:
            while chunk := await file.read(1024 * 1024):
                file_size += len(chunk)
                if file_size > max_bytes:
                    raise HTTPException(status_code=413,
                                        detail=f"File exceeds the {settings.max_upload_size_mb} MiB upload limit.")
                target.write(chunk)
    except Exception:
        _remove_folder(folder)
        raise
    finally:
        await file.close()
    if file_size == 0:
        _remove_folder(folder)
        raise HTTPException(status_code=422, detail="Uploaded document is empty.")
    document_name = (name or Path(original_name).stem).strip()[:255]
    if not document_name:
        _remove_folder(folder)
        raise HTTPException(status_code=422, detail="Document name cannot be blank.")
    document = KnowledgeDocument(
        id=document_id, project_id=project_id, name=document_name,
        file_path=_relative_path(original_path), file_type=extension[1:], file_size=file_size,
        status="processing", extra_metadata=json.dumps({
            "original_filename": original_name,
            "content_type": file.content_type,
            "uploaded_by": current_user.id,
        }, ensure_ascii=False),
    )
    db.add(document)
    try:
        await db.commit()
    except Exception:
        _remove_folder(folder)
        raise
    await db.refresh(document)
    knowledge_processing_manager.schedule(document.id)
    return _document_read(document)


@router.get("/projects/{project_id}/knowledge/documents", response_model=list[KnowledgeDocumentRead])
async def list_knowledge_documents(project_id: str, current_user: User = Depends(get_current_user),
                                   db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(KnowledgeDocument).where(
        KnowledgeDocument.project_id == project_id
    ).order_by(KnowledgeDocument.created_at.desc()))).scalars().all()
    return [_document_read(row) for row in rows]


@router.get("/knowledge/documents/{document_id}", response_model=KnowledgeDocumentRead)
async def get_knowledge_document(document_id: str, current_user: User = Depends(get_current_user),
                                 db: AsyncSession = Depends(get_db)):
    document = await _get_document(db, document_id)
    await require_project_access(db, document.project_id, current_user.id)
    return _document_read(document)


@router.get("/knowledge/documents/{document_id}/original")
async def download_knowledge_document(document_id: str, current_user: User = Depends(get_current_user),
                                      db: AsyncSession = Depends(get_db)):
    document = await _get_document(db, document_id)
    await require_project_access(db, document.project_id, current_user.id)
    path = _stored_path(document.file_path)
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Original knowledge document was not found.")
    original_name = _metadata(document).get("original_filename", f"document.{document.file_type or 'bin'}")
    return FileResponse(path, filename=_safe_name(original_name), media_type="application/octet-stream")


@router.delete("/knowledge/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_document(document_id: str, current_user: User = Depends(get_current_user),
                                    db: AsyncSession = Depends(get_db)):
    document = await _get_document(db, document_id)
    await require_project_access(db, document.project_id, current_user.id, write=True)
    if document.status == "processing":
        raise HTTPException(status_code=409, detail="Wait for indexing to finish before deleting the document.")
    cited = (await db.execute(select(Citation.id).join(DocumentChunk).where(
        DocumentChunk.document_id == document.id
    ).limit(1))).scalar_one_or_none()
    if cited:
        raise HTTPException(status_code=409, detail="Document has saved workflow citations and cannot be deleted.")
    folder = _document_folder(document.project_id, document.id)
    await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
    await db.delete(document)
    await db.commit()
    await asyncio.to_thread(_remove_folder, folder)


@router.post("/projects/{project_id}/knowledge/search")
async def search_project_knowledge(project_id: str, body: KnowledgeSearchRequest,
                                   current_user: User = Depends(get_current_user),
                                   db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    citations = await search_document_chunks(db, project_id, body.query, limit=body.limit)
    return {"project_id": project_id, "query": body.query, "retrieval_method": "local_feature_hash_cosine",
            "citations": citations}


async def _process_document(document_id: str) -> None:
    async with async_session() as db:
        document = await db.get(KnowledgeDocument, document_id)
        if document is None:
            return
        path = _stored_path(document.file_path)
        extension = f".{document.file_type or ''}"
        metadata = _metadata(document)
        project_id = document.project_id
    try:
        if path is None or not path.is_file():
            raise DocumentParseError("Stored source document was not found.")
        chunks, extraction = await asyncio.to_thread(extract_document, path, extension)
        if len(chunks) > 10_000:
            raise DocumentParseError("Document exceeds the 10,000 searchable chunk limit.")
        async with async_session() as db:
            document = await db.get(KnowledgeDocument, document_id)
            if document is None:
                return
            for index, chunk in enumerate(chunks):
                vector = embed_text(chunk["content"])
                chunk_id = str(uuid4())
                db.add(DocumentChunk(
                    id=chunk_id, document_id=document_id, content=chunk["content"],
                    page_number=chunk["page_number"], chunk_index=index, embedding_id=chunk_id,
                    extra_metadata=json.dumps({"embedding": json.loads(encode_embedding(vector)),
                                               "embedding_method": "blake2b_feature_hash_v1"},
                                              ensure_ascii=False, separators=(",", ":")),
                ))
            document.page_count = extraction["page_count"]
            document.chunk_count = len(chunks)
            document.status = "indexed"
            document.extra_metadata = json.dumps({**metadata, **extraction}, ensure_ascii=False)
            await db.commit()
    except Exception as exc:
        message = str(exc) if isinstance(exc, (DocumentParseError, ValueError)) else "Document indexing failed; inspect server logs."
        logger.exception("Knowledge document %s indexing failed", document_id)
        async with async_session() as db:
            document = await db.get(KnowledgeDocument, document_id)
            if document is not None:
                document.status = "error"
                document.extra_metadata = json.dumps({**metadata, "processing_error": message[:2000]},
                                                      ensure_ascii=False)
                await db.commit()


async def _get_document(db: AsyncSession, document_id: str) -> KnowledgeDocument:
    document = await db.get(KnowledgeDocument, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    return document


def _document_read(document: KnowledgeDocument) -> KnowledgeDocumentRead:
    metadata = _metadata(document)
    public_metadata = {key: value for key, value in metadata.items()
                       if not key.startswith("_")}
    return KnowledgeDocumentRead(
        id=document.id, project_id=document.project_id, name=document.name, file_type=document.file_type,
        file_size=document.file_size, status=document.status, page_count=document.page_count,
        chunk_count=document.chunk_count, metadata=public_metadata, created_at=document.created_at,
    )


def _metadata(document: KnowledgeDocument) -> dict:
    try:
        value = json.loads(document.extra_metadata or "{}")
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def _safe_name(value: str) -> str:
    value = value.replace("\\", "/").split("/")[-1].strip()
    value = "".join(char for char in value if ord(char) >= 32 and char not in "\r\n")
    return value[:255] or "document"


def _document_folder(project_id: str, document_id: str) -> Path:
    root = Path(settings.upload_dir).resolve()
    folder = (root / "knowledge" / project_id / document_id).resolve()
    if not folder.is_relative_to(root):
        raise HTTPException(status_code=400, detail="Unsafe knowledge storage path.")
    return folder


def _relative_path(path: Path) -> str:
    root = Path(settings.upload_dir).resolve()
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("Knowledge document path escaped upload root")
    return resolved.relative_to(root).as_posix()


def _stored_path(relative: str | None) -> Path | None:
    if not relative:
        return None
    root = Path(settings.upload_dir).resolve()
    path = (root / PurePosixPath(relative)).resolve()
    return path if path.is_relative_to(root) else None


def _remove_folder(folder: Path) -> None:
    if not folder.exists() or not folder.is_dir():
        return
    root = Path(settings.upload_dir).resolve()
    resolved = folder.resolve()
    if resolved.is_relative_to(root):
        for child in resolved.iterdir():
            if child.is_file() or child.is_symlink():
                child.unlink(missing_ok=True)
        resolved.rmdir()
