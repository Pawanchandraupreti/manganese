"""Read-only project observability backed by persisted workflow and provider events."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_admin
from app.database import get_db
from app.models.models import (
    AgentLog, AgentTask, ApiErrorEvent, LLMCall, ProjectMember, ToolExecution,
    User, ValidationResult, WorkflowExecution,
)
from app.projects.access import require_project_access


router = APIRouter(prefix="/api/v1", tags=["observability"])
MAX_PAGE_SIZE = 200


@router.get("/observability/summary")
async def system_observability_summary(current_user: User = Depends(require_admin),
                                       db: AsyncSession = Depends(get_db)):
    workflows = (await db.execute(select(WorkflowExecution))).scalars().all()
    tasks = (await db.execute(select(AgentTask))).scalars().all()
    tools = (await db.execute(select(ToolExecution))).scalars().all()
    validations = (await db.execute(select(ValidationResult))).scalars().all()
    llm_rows = (await db.execute(select(LLMCall))).scalars().all()
    api_errors = (await db.execute(select(ApiErrorEvent))).scalars().all()
    return {
        "workflow_executions": len(workflows), "workflow_statuses": _counts(row.status for row in workflows),
        "agent_executions": len(tasks), "agent_statuses": _counts(row.status for row in tasks),
        "agent_retries": sum(max(0, (row.attempt_count or 0) - 1) for row in tasks),
        "agent_duration_ms_total": sum(row.duration_ms or 0 for row in tasks),
        "tool_executions": len(tools), "tool_statuses": _counts(row.status or "unknown" for row in tools),
        "tool_duration_ms_total": sum(row.duration_ms or 0 for row in tools),
        "validation_checks_passed": sum(row.passed or 0 for row in validations),
        "validation_checks_failed": sum(row.failed or 0 for row in validations),
        "validation_warnings": sum(row.warnings or 0 for row in validations),
        "llm_calls": len(llm_rows), "llm_failures": sum(row.status == "failed" for row in llm_rows),
        "llm_duration_ms_total": sum(row.duration_ms for row in llm_rows),
        "llm_input_tokens": _token_sum(row.input_tokens for row in llm_rows),
        "llm_output_tokens": _token_sum(row.output_tokens for row in llm_rows),
        "api_errors": len(api_errors),
    }


@router.get("/projects/{project_id}/observability/summary")
async def project_observability_summary(project_id: str, current_user: User = Depends(get_current_user),
                                        db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    workflows = (await db.execute(select(WorkflowExecution).where(
        WorkflowExecution.project_id == project_id
    ))).scalars().all()
    task_rows = (await db.execute(select(AgentTask).join(WorkflowExecution).where(
        WorkflowExecution.project_id == project_id
    ))).scalars().all()
    task_ids = [row.id for row in task_rows]
    tool_rows = []
    validations = []
    if task_ids:
        tool_rows = (await db.execute(select(ToolExecution).where(
            ToolExecution.task_id.in_(task_ids)
        ))).scalars().all()
        validations = (await db.execute(select(ValidationResult).where(
            ValidationResult.task_id.in_(task_ids)
        ))).scalars().all()
    llm_rows = (await db.execute(select(LLMCall).where(LLMCall.project_id == project_id))).scalars().all()
    errors = (await db.execute(select(func.count()).select_from(ApiErrorEvent).where(
        ApiErrorEvent.project_id == project_id
    ))).scalar_one()
    return {
        "project_id": project_id,
        "workflow_executions": len(workflows),
        "workflow_statuses": _counts(row.status for row in workflows),
        "agent_executions": len(task_rows),
        "agent_statuses": _counts(row.status for row in task_rows),
        "agent_retries": sum(max(0, (row.attempt_count or 0) - 1) for row in task_rows),
        "agent_duration_ms_total": sum(row.duration_ms or 0 for row in task_rows),
        "tool_executions": len(tool_rows),
        "tool_statuses": _counts((row.status or "unknown") for row in tool_rows),
        "tool_duration_ms_total": sum(row.duration_ms or 0 for row in tool_rows),
        "validation_checks_passed": sum(row.passed or 0 for row in validations),
        "validation_checks_failed": sum(row.failed or 0 for row in validations),
        "validation_warnings": sum(row.warnings or 0 for row in validations),
        "llm_calls": len(llm_rows),
        "llm_failures": sum(row.status == "failed" for row in llm_rows),
        "llm_duration_ms_total": sum(row.duration_ms for row in llm_rows),
        "llm_input_tokens": _token_sum(row.input_tokens for row in llm_rows),
        "llm_output_tokens": _token_sum(row.output_tokens for row in llm_rows),
        "api_errors": int(errors),
    }


@router.get("/projects/{project_id}/observability/workflows")
async def project_workflow_history(project_id: str, limit: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
                                   current_user: User = Depends(get_current_user),
                                   db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(WorkflowExecution).where(
        WorkflowExecution.project_id == project_id
    ).order_by(WorkflowExecution.started_at.desc()).limit(limit))).scalars().all()
    return {"workflows": [{"id": row.id, "workflow_type": row.workflow_type, "status": row.status,
                            "started_at": _iso(row.started_at), "completed_at": _iso(row.completed_at),
                            "error": row.error} for row in rows]}


@router.get("/projects/{project_id}/observability/agents")
async def project_agent_history(project_id: str, limit: int = Query(default=100, ge=1, le=MAX_PAGE_SIZE),
                                current_user: User = Depends(get_current_user),
                                db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(AgentTask).join(WorkflowExecution).where(
        WorkflowExecution.project_id == project_id
    ).order_by(AgentTask.started_at.desc()).limit(limit))).scalars().all()
    return {"agents": [{"task_id": row.id, "workflow_id": row.workflow_id, "agent_type": row.agent_type,
                        "status": row.status, "duration_ms": row.duration_ms,
                        "attempt_count": row.attempt_count, "started_at": _iso(row.started_at),
                        "completed_at": _iso(row.completed_at), "error": row.error,
                        "input": _json(row.input), "output": _json(row.output)} for row in rows]}


@router.get("/projects/{project_id}/observability/tools")
async def project_tool_history(project_id: str, limit: int = Query(default=100, ge=1, le=MAX_PAGE_SIZE),
                               current_user: User = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(ToolExecution, AgentTask).join(
        AgentTask, AgentTask.id == ToolExecution.task_id
    ).join(WorkflowExecution, WorkflowExecution.id == AgentTask.workflow_id).where(
        WorkflowExecution.project_id == project_id
    ).order_by(ToolExecution.created_at.desc()).limit(limit))).all()
    return {"tools": [{"id": tool.id, "task_id": task.id, "agent_type": task.agent_type,
                       "tool_name": tool.tool_name, "status": tool.status,
                       "duration_ms": tool.duration_ms, "created_at": _iso(tool.created_at),
                       "input": _json(tool.tool_input), "output": _json(tool.tool_output)}
                      for tool, task in rows]}


@router.get("/projects/{project_id}/observability/logs")
async def project_execution_logs(project_id: str, limit: int = Query(default=100, ge=1, le=MAX_PAGE_SIZE),
                                 current_user: User = Depends(get_current_user),
                                 db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(AgentLog, AgentTask).join(
        AgentTask, AgentTask.id == AgentLog.task_id
    ).join(WorkflowExecution, WorkflowExecution.id == AgentTask.workflow_id).where(
        WorkflowExecution.project_id == project_id
    ).order_by(AgentLog.timestamp.desc()).limit(limit))).all()
    return {"logs": [{"id": log.id, "task_id": task.id, "agent_type": task.agent_type,
                      "level": log.level, "message": log.message,
                      "metadata": _json(log.extra_metadata), "timestamp": _iso(log.timestamp)}
                     for log, task in rows]}


@router.get("/projects/{project_id}/observability/validations")
async def project_validation_history(project_id: str, limit: int = Query(default=100, ge=1, le=MAX_PAGE_SIZE),
                                     current_user: User = Depends(get_current_user),
                                     db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(ValidationResult, AgentTask).join(
        AgentTask, AgentTask.id == ValidationResult.task_id
    ).join(WorkflowExecution, WorkflowExecution.id == AgentTask.workflow_id).where(
        WorkflowExecution.project_id == project_id
    ).order_by(AgentTask.completed_at.desc()).limit(limit))).all()
    return {"validations": [{"id": result.id, "task_id": task.id, "workflow_id": task.workflow_id,
                              "agent_type": task.agent_type, "overall_status": result.overall_status,
                              "passed": result.passed or 0, "failed": result.failed or 0,
                              "warnings": result.warnings or 0, "checks": _json(result.checks)}
                             for result, task in rows]}


@router.get("/projects/{project_id}/observability/api-errors")
async def project_api_error_history(project_id: str, limit: int = Query(default=100, ge=1, le=MAX_PAGE_SIZE),
                                    current_user: User = Depends(get_current_user),
                                    db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(ApiErrorEvent).where(
        ApiErrorEvent.project_id == project_id
    ).order_by(ApiErrorEvent.created_at.desc()).limit(limit))).scalars().all()
    return {"api_errors": [{"id": row.id, "method": row.method, "path": row.path,
                             "status_code": row.status_code, "created_at": _iso(row.created_at)}
                            for row in rows]}


@router.get("/projects/{project_id}/observability/llm-calls")
async def project_llm_calls(project_id: str, limit: int = Query(default=100, ge=1, le=MAX_PAGE_SIZE),
                            current_user: User = Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)):
    await require_project_access(db, project_id, current_user.id)
    rows = (await db.execute(select(LLMCall).where(
        LLMCall.project_id == project_id
    ).order_by(LLMCall.created_at.desc()).limit(limit))).scalars().all()
    return {"llm_calls": [{"id": row.id, "provider": row.provider, "model": row.model,
                           "agent_id": row.agent_id, "status": row.status,
                           "duration_ms": row.duration_ms, "input_tokens": row.input_tokens,
                           "output_tokens": row.output_tokens, "created_at": _iso(row.created_at)}
                          for row in rows]}


@router.get("/observability/api-errors")
async def recent_api_errors(limit: int = Query(default=100, ge=1, le=MAX_PAGE_SIZE),
                            current_user: User = Depends(require_admin),
                            db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(ApiErrorEvent).order_by(ApiErrorEvent.created_at.desc()).limit(limit))).scalars().all()
    return {"api_errors": [{"id": row.id, "user_id": row.user_id, "project_id": row.project_id,
                             "method": row.method, "path": row.path, "status_code": row.status_code,
                             "created_at": _iso(row.created_at)} for row in rows]}


@router.get("/observability/llm-calls")
async def system_llm_calls(limit: int = Query(default=100, ge=1, le=MAX_PAGE_SIZE),
                           current_user: User = Depends(require_admin),
                           db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(LLMCall).order_by(LLMCall.created_at.desc()).limit(limit))).scalars().all()
    return {"llm_calls": [{"id": row.id, "project_id": row.project_id, "provider": row.provider,
                           "model": row.model, "agent_id": row.agent_id, "status": row.status,
                           "duration_ms": row.duration_ms, "input_tokens": row.input_tokens,
                           "output_tokens": row.output_tokens, "created_at": _iso(row.created_at)}
                          for row in rows]}


def _counts(values):
    result = {}
    for value in values:
        result[value] = result.get(value, 0) + 1
    return result


def _token_sum(values):
    values = [value for value in values if value is not None]
    return sum(values) if values else None


def _iso(value):
    return value.isoformat() if value else None


def _json(value):
    if value is None:
        return None
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return value
