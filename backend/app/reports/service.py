"""Build a factual intelligence report from persisted project evidence."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.knowledge.retrieval import search_document_chunks
from app.models.models import (
    AgentTask, Citation, Dataset, DocumentChunk, DrillHole, GeologicalSample, KnowledgeDocument, MiningArea,
    ProductionScenario, Project, ProjectMemory, ReserveAssessment, SpatialLayer,
    ValidationResult, WorkflowExecution,
)


async def build_project_report(db: AsyncSession, project_id: str) -> dict[str, Any]:
    project = await db.get(Project, project_id)
    if project is None:
        raise ValueError("Project not found")
    areas = (await db.execute(select(MiningArea).where(MiningArea.project_id == project_id))).scalars().all()
    datasets = (await db.execute(select(Dataset).where(Dataset.project_id == project_id))).scalars().all()
    holes = (await db.execute(select(DrillHole).where(DrillHole.project_id == project_id))).scalars().all()
    samples = (await db.execute(select(GeologicalSample).join(DrillHole).where(
        DrillHole.project_id == project_id
    ))).scalars().all()
    layers = (await db.execute(select(SpatialLayer).where(SpatialLayer.project_id == project_id))).scalars().all()
    assessments = (await db.execute(select(ReserveAssessment).where(
        ReserveAssessment.project_id == project_id
    ).order_by(ReserveAssessment.created_at.desc()))).scalars().all()
    scenarios = (await db.execute(select(ProductionScenario).where(
        ProductionScenario.project_id == project_id
    ).order_by(ProductionScenario.created_at.desc()))).scalars().all()
    documents = (await db.execute(select(KnowledgeDocument).where(
        KnowledgeDocument.project_id == project_id
    ).order_by(KnowledgeDocument.created_at.desc()))).scalars().all()
    memories = (await db.execute(select(ProjectMemory).where(
        ProjectMemory.project_id == project_id
    ).order_by(ProjectMemory.created_at.desc()))).scalars().all()
    workflows = (await db.execute(select(WorkflowExecution).where(
        WorkflowExecution.project_id == project_id
    ).order_by(WorkflowExecution.started_at.desc()))).scalars().all()
    tasks = (await db.execute(select(AgentTask).join(WorkflowExecution).where(
        WorkflowExecution.project_id == project_id
    ).order_by(AgentTask.started_at.desc()))).scalars().all()
    task_ids = [row.id for row in tasks]
    validations = []
    citations = []
    if task_ids:
        validations = (await db.execute(select(ValidationResult).where(
            ValidationResult.task_id.in_(task_ids)
        ))).scalars().all()
        citation_rows = (await db.execute(
            select(Citation, AgentTask, DocumentChunk, KnowledgeDocument)
            .join(AgentTask, AgentTask.id == Citation.task_id)
            .join(WorkflowExecution, WorkflowExecution.id == AgentTask.workflow_id)
            .join(DocumentChunk, DocumentChunk.id == Citation.chunk_id)
            .join(KnowledgeDocument, KnowledgeDocument.id == DocumentChunk.document_id)
            .where(WorkflowExecution.project_id == project_id)
        )).all()
        citations = [_citation_payload(row) for row in citation_rows]

    grade_values = [float(row.grade_mn) for row in samples if row.grade_mn is not None]
    grade_stats = None
    if grade_values:
        from app.reserves.tools import grade_statistics
        grade_stats = grade_statistics(grade_values).model_dump(mode="json")

    spatial_findings = {
        "mining_areas": [{"name": row.name, "area_sq_km": row.area_sq_km,
                          "boundary_available": bool(row.boundary_geojson)} for row in areas],
        "spatial_layers": [{"name": row.name, "layer_type": row.layer_type, "visible": row.visible,
                            "geojson_available": bool(row.geojson)} for row in layers],
        "completed_geospatial_tasks": [
            {"task_id": _task_name(row), "status": row.status, "result": _load_json(row.output)}
            for row in tasks if row.agent_type == "geospatial_analyst" and row.status == "completed"
        ][:20],
    }
    reserve_data = [
        {"id": row.id, "methodology": row.methodology, "status": row.status,
         "confidence_score": row.confidence_score, "evidence_summary": row.evidence_summary,
         "resource_estimate": _load_json(row.resource_estimate),
         "assumptions": _load_json(row.assumptions)} for row in assessments
    ]
    production_data = [
        {"id": row.id, "name": row.name, "status": row.status,
         "parameters": _load_json(row.parameters), "results": _load_json(row.results)}
        for row in scenarios
    ]
    validation_data = [
        {"task_id": row.task_id, "passed": row.passed, "failed": row.failed,
         "warnings": row.warnings, "overall_status": row.overall_status,
         "checks": _load_json(row.checks)} for row in validations
    ]
    if not citations and documents:
        retrieval_query = f"{project.name} {project.description or ''} manganese geology grade evidence"
        citations = await search_document_chunks(db, project_id, retrieval_query, limit=10)

    assumptions: list[dict[str, Any]] = []
    for row in reserve_data:
        assumptions.extend({"statement": statement, "source": row.get("methodology"),
                            "source_id": row["id"]}
                           for statement in _string_list(row.get("assumptions")))
    for scenario in production_data:
        result = scenario.get("results") or {}
        assumptions.extend({"statement": statement, "source": "production scenario",
                            "source_id": scenario["id"]}
                           for statement in _string_list((result.get("provenance") or {}).get("assumptions")))
    assumptions.extend({"statement": f"{row.key}: {row.value}", "source": row.source,
                         "memory_id": row.id, "category": row.memory_type}
                        for row in memories if row.memory_type == "assumption" and row.value)
    limitations = [
        "This report is a project evidence summary, not a certified resource, reserve, feasibility study, or operating forecast.",
        "Calculated grades describe entered samples only and do not establish geological continuity.",
    ]
    if not grade_values:
        limitations.append("No manganese assay values are stored for this project; grade statistics are unavailable.")
    if not areas:
        limitations.append("No mining area is stored; project-scale spatial area calculations are unavailable.")
    if not reserve_data:
        limitations.append("No persisted reserve assessment is available; resource quantities are not inferred from assays alone.")
    if not citations:
        limitations.append("No retrieved or workflow-saved document citations are available for this report.")
    recommendations = []
    if not documents:
        recommendations.append("Upload geological reports or field logs to enable source-cited document retrieval.")
    if not grade_values:
        recommendations.append("Add sample assay records before interpreting manganese grade distributions.")
    if not areas:
        recommendations.append("Add a validated mining boundary before assessing project-scale spatial coverage.")
    if not reserve_data:
        recommendations.append("Create an explicit resource scenario with area, thickness, density, grade, recovery, and assumptions.")
    if not recommendations:
        recommendations.append("Review the evidence and assumptions with a qualified geological and mining team before operational decisions.")

    return {
        "report_version": 1,
        "project": {"id": project.id, "name": project.name, "description": project.description,
                    "status": project.status, "created_at": project.created_at.isoformat()},
        "project_summary": {"mining_areas": len(areas), "datasets": len(datasets),
                            "drill_holes": len(holes), "geological_samples": len(samples),
                            "spatial_layers": len(layers), "knowledge_documents": len(documents),
                            "production_scenarios": len(scenarios), "workflows": len(workflows)},
        "datasets": [{"name": row.name, "type": row.type, "status": row.status,
                      "file_size": row.file_size} for row in datasets],
        "spatial_findings": spatial_findings,
        "geological_evidence": {"drill_hole_count": len(holes), "sample_count": len(samples),
                                "graded_sample_count": len(grade_values), "grade_statistics": grade_stats},
        "reserve_scenarios": reserve_data,
        "production_scenarios": production_data,
        "assumptions": [json.loads(value) for value in sorted({
            json.dumps(item, ensure_ascii=False, sort_keys=True) for item in assumptions
        })],
        "uncertainty": {"reserve_assessments": [
            {"assessment_id": row["id"], "confidence_score": row["confidence_score"],
             "status": row["status"]} for row in reserve_data
        ], "grade_sample_count": len(grade_values), "validation_warnings": sum(
            row["warnings"] or 0 for row in validation_data)},
        "validation_results": validation_data,
        "citations": citations,
        "recommendations": recommendations,
        "limitations": limitations,
        "evidence_labels": {"user_input": "persisted project records and memory", "calculated": "sample statistics",
                            "retrieved": "citation passages refer to stored document chunks",
                            "interpretation": "recommendations are deterministic rules, not LLM conclusions"},
    }


def _citation_payload(row) -> dict:
    citation, task, chunk, document = row
    return {"document_id": document.id, "document_name": document.name, "page_number": chunk.page_number,
            "passage": citation.excerpt or chunk.content or "", "chunk_id": chunk.id,
            "source_metadata": _load_json(document.extra_metadata),
            "relevance_score": citation.relevance_score, "workflow_task_id": task.id}


def _task_name(row) -> str:
    try:
        return json.loads(row.input or "{}").get("__workflow_task_id", row.id)
    except (TypeError, ValueError):
        return row.id


def _load_json(value: str | None):
    if not value:
        return None
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return value


def _string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, dict):
        return [f"{key}: {item}" for key, item in value.items()]
    return []
