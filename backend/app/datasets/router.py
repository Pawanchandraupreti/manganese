"""Safe dataset upload, background processing, and normalized-data retrieval."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path, PurePosixPath
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.config import settings
from app.database import async_session, get_db
from app.datasets.parsers import DatasetParseError, parse_dataset
from app.datasets.schemas import DatasetRead
from app.models.models import Dataset, User
from app.projects.access import require_project_access


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["datasets"])
SUPPORTED_EXTENSIONS = {".geojson", ".json", ".csv", ".kml", ".zip", ".xlsx", ".xlsm"}
UPLOAD_CHUNK_BYTES = 1024 * 1024


class DatasetProcessingManager:
    """Track in-process parsers and resume persisted processing rows on startup."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task] = set()

    def schedule(self, dataset_id: str, source_crs: str | None, sheet_name: str | None) -> None:
        task = asyncio.create_task(_process_dataset_background(dataset_id, source_crs, sheet_name),
                                   name=f"dataset:{dataset_id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def resume_processing(self) -> None:
        async with async_session() as db:
            rows = (await db.execute(select(Dataset).where(Dataset.status == "processing"))).scalars().all()
            pending = [(row.id, _metadata(row)) for row in rows]
        for dataset_id, metadata in pending:
            self.schedule(dataset_id, metadata.get("source_crs_requested"),
                          metadata.get("worksheet_requested"))

    async def shutdown(self) -> None:
        tasks = tuple(self._tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


dataset_processing_manager = DatasetProcessingManager()


@router.post("/projects/{project_id}/datasets", response_model=DatasetRead,
             status_code=status.HTTP_202_ACCEPTED)
async def upload_dataset(project_id: str,
                         file: UploadFile = File(...), name: str | None = Form(default=None),
                         source_crs: str | None = Form(default=None), sheet_name: str | None = Form(default=None),
                         current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id, write=True)
    original_name = _safe_original_name(file.filename or "")
    extension = Path(original_name).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Supported uploads are GeoJSON, CSV, KML, Shapefile ZIP, and XLSX.")
    if source_crs and len(source_crs) > 256:
        raise HTTPException(status_code=422, detail="Source CRS must be at most 256 characters.")
    if sheet_name and len(sheet_name) > 255:
        raise HTTPException(status_code=422, detail="Worksheet name must be at most 255 characters.")
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    if file.size is not None and file.size > max_bytes:
        await file.close()
        raise HTTPException(status_code=413, detail=f"File exceeds the {settings.max_upload_size_mb} MiB upload limit.")

    dataset_id = str(uuid4())
    folder = _dataset_folder(project_id, dataset_id)
    folder.mkdir(parents=True, exist_ok=False)
    original_path = folder / f"original{extension}"
    size = 0
    try:
        with original_path.open("wb") as target:
            while chunk := await file.read(UPLOAD_CHUNK_BYTES):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(status_code=413,
                                        detail=f"File exceeds the {settings.max_upload_size_mb} MiB upload limit.")
                target.write(chunk)
    except Exception:
        _remove_folder(folder)
        raise
    finally:
        await file.close()
    if size == 0:
        _remove_folder(folder)
        raise HTTPException(status_code=422, detail="Uploaded file is empty.")

    dataset = Dataset(
        id=dataset_id, project_id=project_id, name=(name or original_name).strip()[:255],
        type=_format_name(extension), file_path=_relative_path(original_path), file_size=size,
        status="processing",
        extra_metadata=json.dumps({"original_filename": original_name, "source_crs_requested": source_crs,
                                  "worksheet_requested": sheet_name}, ensure_ascii=False),
    )
    if not dataset.name:
        _remove_folder(folder)
        raise HTTPException(status_code=422, detail="Dataset name cannot be blank.")
    db.add(dataset)
    try:
        await db.commit()
    except Exception:
        _remove_folder(folder)
        raise
    await db.refresh(dataset)
    dataset_processing_manager.schedule(dataset.id, source_crs, sheet_name)
    return _dataset_read(dataset)


@router.get("/projects/{project_id}/datasets", response_model=list[DatasetRead])
async def list_datasets(project_id: str, current_user: User = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(Dataset).where(Dataset.project_id == project_id)
                             .order_by(Dataset.created_at.desc()))).scalars().all()
    return [_dataset_read(item) for item in rows]


@router.get("/datasets/{dataset_id}", response_model=DatasetRead)
async def get_dataset(dataset_id: str, current_user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    dataset = await _get_dataset(db, dataset_id)
    await require_project_access(db, dataset.project_id, current_user.id)
    return _dataset_read(dataset)


@router.get("/datasets/{dataset_id}/data")
async def get_normalized_dataset(dataset_id: str, current_user: User = Depends(get_current_user),
                                db: AsyncSession = Depends(get_db)):
    dataset = await _get_dataset(db, dataset_id)
    await require_project_access(db, dataset.project_id, current_user.id)
    if dataset.status == "processing":
        raise HTTPException(status_code=409, detail="Dataset processing is still in progress.")
    if dataset.status != "ready":
        raise HTTPException(status_code=409, detail="Dataset has no normalized output.")
    metadata = _metadata(dataset)
    normalized_path = _stored_file_path(metadata.get("_normalized_path"))
    if normalized_path is None or not normalized_path.is_file():
        raise HTTPException(status_code=404, detail="Normalized dataset output was not found.")
    try:
        data = await asyncio.to_thread(normalized_path.read_text, encoding="utf-8")
        return JSONResponse(content=json.loads(data))
    except (OSError, json.JSONDecodeError) as exc:
        logger.exception("Could not load normalized dataset %s", dataset_id)
        raise HTTPException(status_code=500, detail="Normalized dataset output could not be read.") from exc


@router.get("/datasets/{dataset_id}/original")
async def download_original_dataset(dataset_id: str, current_user: User = Depends(get_current_user),
                                    db: AsyncSession = Depends(get_db)):
    dataset = await _get_dataset(db, dataset_id)
    await require_project_access(db, dataset.project_id, current_user.id)
    original_path = _stored_file_path(dataset.file_path)
    if original_path is None or not original_path.is_file():
        raise HTTPException(status_code=404, detail="Original upload was not found.")
    filename = _metadata(dataset).get("original_filename", f"dataset-{dataset.id}")
    return FileResponse(original_path, filename=_safe_original_name(filename), media_type="application/octet-stream")


@router.delete("/datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dataset(dataset_id: str, current_user: User = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)):
    dataset = await _get_dataset(db, dataset_id)
    await require_project_access(db, dataset.project_id, current_user.id, write=True)
    if dataset.status == "processing":
        raise HTTPException(status_code=409, detail="Wait for dataset processing to finish before deleting it.")
    folder = _dataset_folder(dataset.project_id, dataset.id)
    await db.delete(dataset)
    await db.commit()
    await asyncio.to_thread(_remove_folder, folder)


async def _process_dataset_background(dataset_id: str, source_crs: str | None, sheet_name: str | None) -> None:
    async with async_session() as db:
        dataset = await db.get(Dataset, dataset_id)
        if dataset is None:
            return
        original_path = _stored_file_path(dataset.file_path)
        if original_path is None:
            dataset.status = "error"
            dataset.extra_metadata = _merge_metadata(dataset, {"processing_error": "Stored upload path was invalid."})
            await db.commit()
            return
        folder = original_path.parent
        extension = original_path.suffix.lower()
    try:
        data, parsed_metadata = await asyncio.to_thread(
            parse_dataset, original_path, extension, source_crs=source_crs, sheet_name=sheet_name
        )
        normalized_path = folder / "normalized.json"
        temporary_path = folder / "normalized.json.tmp"
        await asyncio.to_thread(_write_json_atomic, temporary_path, normalized_path, data)
        metadata = {
            **parsed_metadata,
            "original_filename": _metadata(dataset).get("original_filename", original_path.name),
            "_normalized_path": _relative_path(normalized_path),
        }
        async with async_session() as db:
            stored = await db.get(Dataset, dataset_id)
            if stored is None:
                return
            stored.status = "ready"
            stored.extra_metadata = json.dumps(metadata, ensure_ascii=False, allow_nan=False)
            await db.commit()
    except Exception as exc:
        message = str(exc) if isinstance(exc, (DatasetParseError, ValueError)) else "Dataset processing failed; inspect server logs."
        logger.exception("Dataset %s processing failed", dataset_id)
        async with async_session() as db:
            stored = await db.get(Dataset, dataset_id)
            if stored is not None:
                stored.status = "error"
                stored.extra_metadata = _merge_metadata(stored, {"processing_error": message[:2000]})
                await db.commit()


async def _get_dataset(db: AsyncSession, dataset_id: str) -> Dataset:
    dataset = await db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found")
    return dataset


def _dataset_read(dataset: Dataset) -> DatasetRead:
    return DatasetRead(id=dataset.id, project_id=dataset.project_id, name=dataset.name,
                       type=dataset.type, file_name=_metadata(dataset).get("original_filename", ""),
                       file_size=dataset.file_size, status=dataset.status,
                       metadata={key: value for key, value in _metadata(dataset).items() if not key.startswith("_")},
                       created_at=dataset.created_at)


def _metadata(dataset: Dataset) -> dict:
    try:
        value = json.loads(dataset.extra_metadata or "{}")
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def _merge_metadata(dataset: Dataset, changes: dict) -> str:
    return json.dumps({**_metadata(dataset), **changes}, ensure_ascii=False)


def _safe_original_name(value: str) -> str:
    name = value.replace("\\", "/").split("/")[-1].strip()
    name = "".join(character for character in name if ord(character) >= 32 and character not in "\r\n")
    return name[:255] or "upload"


def _dataset_folder(project_id: str, dataset_id: str) -> Path:
    root = Path(settings.upload_dir).resolve()
    folder = (root / project_id / dataset_id).resolve()
    if not folder.is_relative_to(root):
        raise HTTPException(status_code=400, detail="Unsafe project storage path.")
    return folder


def _relative_path(path: Path) -> str:
    root = Path(settings.upload_dir).resolve()
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("Dataset storage path escaped upload root")
    return resolved.relative_to(root).as_posix()


def _stored_file_path(relative: str | None) -> Path | None:
    if not relative:
        return None
    root = Path(settings.upload_dir).resolve()
    path = (root / PurePosixPath(relative)).resolve()
    return path if path.is_relative_to(root) else None


def _write_json_atomic(temporary_path: Path, final_path: Path, value: dict) -> None:
    with temporary_path.open("w", encoding="utf-8", newline="\n") as output:
        json.dump(value, output, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    os.replace(temporary_path, final_path)


def _remove_folder(path: Path) -> None:
    if not path.exists() or not path.is_dir():
        return
    root = Path(settings.upload_dir).resolve()
    resolved = path.resolve()
    if resolved.is_relative_to(root):
        for child in resolved.iterdir():
            if child.is_file() or child.is_symlink():
                child.unlink(missing_ok=True)
        resolved.rmdir()


def _format_name(extension: str) -> str:
    return {".geojson": "geojson", ".json": "geojson", ".csv": "csv", ".kml": "kml",
            ".zip": "shapefile", ".xlsx": "excel", ".xlsm": "excel"}[extension]
