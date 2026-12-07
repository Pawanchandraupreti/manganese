"""Authenticated project report creation, history, and PDF export."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from html import escape
from io import BytesIO
from pathlib import Path, PurePosixPath
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.config import settings
from app.database import get_db
from app.models.models import Project, Report, User
from app.projects.access import require_project_access
from app.reports.schemas import ReportGenerateRequest, ReportRead
from app.reports.service import build_project_report


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["reports"])


@router.post("/projects/{project_id}/reports", response_model=ReportRead,
             status_code=status.HTTP_201_CREATED)
async def generate_project_report(project_id: str, body: ReportGenerateRequest,
                                  current_user: User = Depends(get_current_user),
                                  db: AsyncSession = Depends(get_db)):
    project = await require_project_access(db, project_id, current_user.id, write=True)
    report_id = str(uuid4())
    title = body.title or f"{project.name} — Project Intelligence Report"
    report = Report(id=report_id, project_id=project_id, title=title,
                    report_type="project_intelligence_v1", status="generating")
    db.add(report)
    await db.commit()
    try:
        content = await build_project_report(db, project_id)
        content["generated_at"] = report.created_at.isoformat()
        pdf_bytes = await asyncio.to_thread(_render_pdf, title, content)
        path = _report_path(project_id, report_id)
        await asyncio.to_thread(_write_atomic, path, pdf_bytes)
        report.content = json.dumps(content, ensure_ascii=False, allow_nan=False)
        report.file_path = _relative_path(path)
        report.status = "ready"
        await db.commit()
        await db.refresh(report)
        return _read(report)
    except Exception as exc:
        await db.rollback()
        logger.exception("Report generation failed for project %s", project_id)
        stored = await db.get(Report, report_id)
        if stored is not None:
            stored.status = "error"
            await db.commit()
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=500, detail="Project report could not be generated.") from exc


@router.get("/projects/{project_id}/reports", response_model=list[ReportRead])
async def list_project_reports(project_id: str, current_user: User = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(Report).where(Report.project_id == project_id)
                             .order_by(Report.created_at.desc()))).scalars().all()
    return [_read(row) for row in rows]


@router.get("/reports/{report_id}", response_model=ReportRead)
async def get_project_report(report_id: str, current_user: User = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)):
    report = await _get_report(db, report_id)
    await require_project_access(db, report.project_id, current_user.id)
    return _read(report)


@router.get("/reports/{report_id}/pdf")
async def download_project_report_pdf(report_id: str, current_user: User = Depends(get_current_user),
                                      db: AsyncSession = Depends(get_db)):
    report = await _get_report(db, report_id)
    await require_project_access(db, report.project_id, current_user.id)
    path = _stored_path(report.file_path)
    if report.status != "ready" or path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Report PDF is not available.")
    return FileResponse(path, filename=f"project-report-{report.id}.pdf", media_type="application/pdf")


@router.delete("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project_report(report_id: str, current_user: User = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    report = await _get_report(db, report_id)
    await require_project_access(db, report.project_id, current_user.id, write=True)
    path = _stored_path(report.file_path)
    await db.delete(report)
    await db.commit()
    if path is not None:
        await asyncio.to_thread(path.unlink, missing_ok=True)


async def _get_report(db: AsyncSession, report_id: str) -> Report:
    row = await db.get(Report, report_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return row


def _read(report: Report) -> ReportRead:
    try:
        content = json.loads(report.content) if report.content else None
    except (ValueError, TypeError):
        content = None
    return ReportRead(id=report.id, project_id=report.project_id, title=report.title,
                      report_type=report.report_type, content=content,
                      status=report.status, created_at=report.created_at)


def _report_path(project_id: str, report_id: str) -> Path:
    root = Path(settings.upload_dir).resolve()
    path = (root / "reports" / project_id / f"{report_id}.pdf").resolve()
    if not path.is_relative_to(root):
        raise HTTPException(status_code=400, detail="Unsafe report storage path.")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _relative_path(path: Path) -> str:
    root = Path(settings.upload_dir).resolve()
    if not path.resolve().is_relative_to(root):
        raise ValueError("Report path escaped the configured storage root")
    return path.resolve().relative_to(root).as_posix()


def _stored_path(value: str | None) -> Path | None:
    if not value:
        return None
    root = Path(settings.upload_dir).resolve()
    path = (root / PurePosixPath(value)).resolve()
    return path if path.is_relative_to(root) else None


def _write_atomic(path: Path, content: bytes) -> None:
    temporary = path.with_suffix(".pdf.tmp")
    temporary.write_bytes(content)
    os.replace(temporary, path)


def _render_pdf(title: str, content: dict) -> bytes:
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm, title=title,
                            author="Manganese Intelligence")
    base = getSampleStyleSheet()
    heading = ParagraphStyle("SectionHeading", parent=base["Heading2"], textColor=colors.HexColor("#163a4a"),
                             spaceBefore=10, spaceAfter=5)
    body = ParagraphStyle("ReportBody", parent=base["BodyText"], alignment=TA_LEFT,
                          fontSize=8.5, leading=12, spaceAfter=4, wordWrap="CJK")
    story = [Paragraph(escape(title), base["Title"]), Spacer(1, 5 * mm)]
    project = content.get("project", {})
    story.append(Paragraph(escape(f"Project: {project.get('name', 'Unknown')}"), base["Heading2"]))
    story.append(Paragraph(escape(f"Generated: {content.get('generated_at', '')}"), body))
    summary = content.get("project_summary", {})
    if summary:
        story.extend([Spacer(1, 2 * mm), Paragraph("Project summary", heading)])
        table_rows = [["Record type", "Count"]] + [[str(key).replace("_", " ").title(), str(value)]
                                                   for key, value in summary.items()]
        table = Table(table_rows, colWidths=[100 * mm, 45 * mm], repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#163a4a")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
            ("FONTSIZE", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
            ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(table)
    for key, value in content.items():
        if key in {"project", "project_summary", "generated_at", "report_version"}:
            continue
        story.append(Paragraph(escape(key.replace("_", " ").title()), heading))
        serialized = json.dumps(value, ensure_ascii=False, indent=2, default=str)
        for start in range(0, len(serialized), 2500):
            piece = serialized[start:start + 2500]
            story.append(Paragraph(escape(piece).replace("\n", "<br/>"), body))
    doc.build(story)
    return output.getvalue()
