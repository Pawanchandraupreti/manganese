"""Bounded text extraction for the supported project knowledge formats."""

from __future__ import annotations

import csv
import zipfile
from pathlib import Path
from typing import Iterable

from docx import Document as WordDocument
from PyPDF2 import PdfReader


MAX_EXTRACTED_CHARACTERS = 10_000_000
MAX_DOCUMENT_PARTS = 2_000
MAX_EXPANDED_DOCX_BYTES = 256 * 1024 * 1024
CHUNK_CHARACTERS = 1_800
CHUNK_OVERLAP = 200


class DocumentParseError(ValueError):
    """A document is malformed, unsupported, or exceeds extraction limits."""


def extract_document(path: Path, extension: str) -> tuple[list[dict], dict]:
    extension = extension.lower()
    if extension == ".pdf":
        pages = _extract_pdf(path)
    elif extension in {".docx"}:
        pages = _extract_docx(path)
    elif extension in {".txt", ".md"}:
        try:
            content = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            raise DocumentParseError("Text documents must be valid UTF-8.") from exc
        pages = [{"page_number": None, "text": content}]
    elif extension == ".csv":
        pages = _extract_csv(path)
    else:
        raise DocumentParseError("Supported documents are PDF, DOCX, TXT, CSV, and Markdown.")
    char_count = sum(len(page["text"]) for page in pages)
    if char_count > MAX_EXTRACTED_CHARACTERS:
        raise DocumentParseError(f"Extracted text exceeds the {MAX_EXTRACTED_CHARACTERS:,} character limit.")
    chunks = chunk_pages(pages)
    if not chunks:
        raise DocumentParseError("No searchable text could be extracted from this document.")
    return chunks, {"page_count": len(pages) if extension == ".pdf" else None,
                    "character_count": char_count, "chunk_count": len(chunks)}


def chunk_pages(pages: Iterable[dict]) -> list[dict]:
    chunks: list[dict] = []
    for page in pages:
        text = page["text"].replace("\x00", " ").strip()
        if not text:
            continue
        start = 0
        while start < len(text):
            end = min(start + CHUNK_CHARACTERS, len(text))
            if end < len(text):
                boundary = text.rfind(" ", start + CHUNK_CHARACTERS // 2, end)
                if boundary > start:
                    end = boundary
            content = text[start:end].strip()
            if content:
                chunks.append({"content": content, "page_number": page["page_number"]})
            if end >= len(text):
                break
            start = max(start + 1, end - CHUNK_OVERLAP)
    return chunks


def _extract_pdf(path: Path) -> list[dict]:
    try:
        reader = PdfReader(str(path), strict=True)
        if reader.is_encrypted:
            try:
                if reader.decrypt("") == 0:
                    raise DocumentParseError("Encrypted PDF documents are not supported.")
            except Exception as exc:
                if isinstance(exc, DocumentParseError):
                    raise
                raise DocumentParseError("Encrypted PDF documents are not supported.") from exc
        if len(reader.pages) > MAX_DOCUMENT_PARTS:
            raise DocumentParseError(f"PDF page limit is {MAX_DOCUMENT_PARTS:,}.")
        pages = []
        extracted = 0
        for index, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            extracted += len(text)
            if extracted > MAX_EXTRACTED_CHARACTERS:
                raise DocumentParseError(
                    f"Extracted text exceeds the {MAX_EXTRACTED_CHARACTERS:,} character limit."
                )
            pages.append({"page_number": index + 1, "text": text})
        return pages
    except DocumentParseError:
        raise
    except Exception as exc:
        raise DocumentParseError("PDF could not be opened or text could not be extracted.") from exc


def _extract_docx(path: Path) -> list[dict]:
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > MAX_DOCUMENT_PARTS or sum(row.file_size for row in members) > MAX_EXPANDED_DOCX_BYTES:
                raise DocumentParseError("DOCX package exceeds the safe archive limits.")
            if any(row.flag_bits & 0x1 for row in members):
                raise DocumentParseError("Encrypted DOCX packages are not supported.")
        document = WordDocument(str(path))
        parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
        for table in document.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text.strip() for cell in row.cells))
        return [{"page_number": None, "text": "\n\n".join(parts)}]
    except DocumentParseError:
        raise
    except Exception as exc:
        raise DocumentParseError("DOCX document is malformed or could not be extracted.") from exc


def _extract_csv(path: Path) -> list[dict]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
                raise DocumentParseError("CSV must have a header row with unique column names.")
            lines = [" | ".join(f"{key}: {value or ''}" for key, value in row.items() if key)
                     for row in reader]
            if len(lines) > 100_000:
                raise DocumentParseError("Knowledge CSV row limit is 100,000.")
        return [{"page_number": None, "text": "\n\n".join(lines)}]
    except DocumentParseError:
        raise
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise DocumentParseError("CSV must be valid UTF-8 with a readable header row.") from exc
