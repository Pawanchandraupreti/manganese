"""Authenticated workflow start, reconnect, approval, cancellation, and event APIs."""

from __future__ import annotations

import json

import jwt
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.workflow.engine import WorkflowEngine
from app.agents.workflow.models import ApprovalRequest, WorkflowCreateRequest
from app.agents.workflow.websocket import workflow_connections
from app.auth.dependencies import get_current_user
from app.auth.service import ALGORITHM, SECRET_KEY
from app.database import async_session, get_db
from app.models.models import (AgentLog, AgentTask, Project, ProjectMember, ToolExecution,
                               User, ValidationResult, WorkflowExecution)


router = APIRouter(tags=["workflows"])
workflow_engine = WorkflowEngine()


@router.post("/api/v1/projects/{project_id}/workflows", status_code=status.HTTP_202_ACCEPTED)
async def create_workflow(project_id: str, body: WorkflowCreateRequest,
                          current_user: User = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    await _require_project_access(db, project_id, current_user.id, write=True)
    try:
        state = await workflow_engine.create(project_id, current_user.id, body.definition)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Unable to create workflow") from exc
    workflow_engine.launch(state.workflow_id)
    return state


@router.get("/api/v1/projects/{project_id}/workflows")
async def list_workflows(project_id: str, current_user: User = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)):
    await _require_project_access(db, project_id, current_user.id, write=False)
    ids = (await db.execute(select(WorkflowExecution.id).where(
        WorkflowExecution.project_id == project_id
    ).order_by(WorkflowExecution.started_at.desc()))).scalars().all()
    states = []
    for workflow_id in ids:
        try:
            states.append((await workflow_engine.get_state(workflow_id)).model_dump(mode="json"))
        except ValueError:
            continue
    return {"workflows": states}


@router.get("/api/v1/workflows/{workflow_id}")
async def get_workflow(workflow_id: str, current_user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    workflow = await _require_workflow(db, workflow_id)
    await _require_project_access(db, workflow.project_id, current_user.id, write=False)
    return (await workflow_engine.get_state(workflow_id)).model_dump(mode="json")


@router.get("/api/v1/workflows/{workflow_id}/trace")
async def get_workflow_trace(workflow_id: str, current_user: User = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)):
    workflow = await _require_workflow(db, workflow_id)
    await _require_project_access(db, workflow.project_id, current_user.id, write=False)
    tasks = (await db.execute(select(AgentTask).where(
        AgentTask.workflow_id == workflow_id
    ))).scalars().all()
    task_ids = [task.id for task in tasks]
    if not task_ids:
        return {"logs": [], "tools": [], "validations": []}
    logs = (await db.execute(select(AgentLog).where(
        AgentLog.task_id.in_(task_ids)
    ).order_by(AgentLog.timestamp.asc()))).scalars().all()
    tools = (await db.execute(select(ToolExecution).where(
        ToolExecution.task_id.in_(task_ids)
    ).order_by(ToolExecution.created_at.asc()))).scalars().all()
    validations = (await db.execute(select(ValidationResult).where(
        ValidationResult.task_id.in_(task_ids)
    ))).scalars().all()
    task_map = {task.id: task for task in tasks}
    return {
        "logs": [{"id": row.id, "task_id": _dag_task_id(task_map[row.task_id]),
                  "agent_type": task_map[row.task_id].agent_type, "level": row.level,
                  "message": row.message, "timestamp": row.timestamp.isoformat()}
                 for row in logs],
        "tools": [{"id": row.id, "task_id": _dag_task_id(task_map[row.task_id]),
                   "agent_type": task_map[row.task_id].agent_type, "tool_name": row.tool_name,
                   "status": row.status, "duration_ms": row.duration_ms,
                   "created_at": row.created_at.isoformat(), "input": _json_value(row.tool_input),
                   "output": _json_value(row.tool_output)} for row in tools],
        "validations": [{"id": row.id, "task_id": _dag_task_id(task_map[row.task_id]),
                         "overall_status": row.overall_status, "passed": row.passed,
                         "failed": row.failed, "warnings": row.warnings,
                         "checks": _json_value(row.checks)} for row in validations],
    }


@router.post("/api/v1/workflows/{workflow_id}/cancel")
async def cancel_workflow(workflow_id: str, current_user: User = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    workflow = await _require_workflow(db, workflow_id)
    await _require_project_access(db, workflow.project_id, current_user.id, write=True)
    try:
        state = await workflow_engine.cancel(workflow_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return state.model_dump(mode="json")


@router.post("/api/v1/workflows/{workflow_id}/tasks/{task_id}/approval")
async def approve_workflow_task(workflow_id: str, task_id: str, body: ApprovalRequest,
                                current_user: User = Depends(get_current_user),
                                db: AsyncSession = Depends(get_db)):
    workflow = await _require_workflow(db, workflow_id)
    await _require_project_access(db, workflow.project_id, current_user.id, write=True)
    try:
        state = await workflow_engine.approve(workflow_id, task_id, body.approved, body.comment)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return state.model_dump(mode="json")


@router.websocket("/api/v1/workflows/{workflow_id}/ws")
async def workflow_events(websocket: WebSocket, workflow_id: str, token: str):
    try:
        claims = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = claims.get("sub")
        if not user_id:
            raise ValueError("Token has no subject")
        async with async_session() as db:
            workflow = await _require_workflow(db, workflow_id)
            await _require_project_access(db, workflow.project_id, user_id, write=False)
        await workflow_connections.stream(
            websocket, workflow_id,
            lambda: _state_dump(workflow_id),
        )
    except (jwt.PyJWTError, ValueError, HTTPException):
        await websocket.close(code=4401)
    except WebSocketDisconnect:
        return


async def _state_dump(workflow_id: str) -> dict:
    return (await workflow_engine.get_state(workflow_id)).model_dump(mode="json")


def _dag_task_id(task: AgentTask) -> str:
    try:
        envelope = json.loads(task.input or "{}")
        return str(envelope.get("__workflow_task_id") or task.id)
    except (TypeError, ValueError):
        return task.id


def _json_value(value: str | None):
    if value is None:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


async def _require_workflow(db: AsyncSession, workflow_id: str) -> WorkflowExecution:
    workflow = await db.get(WorkflowExecution, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return workflow


async def _require_project_access(db: AsyncSession, project_id: str, user_id: str, write: bool) -> Project:
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    member = (await db.execute(select(ProjectMember).where(
        ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
    ))).scalars().first()
    if project.owner_id != user_id and member is None:
        raise HTTPException(status_code=403, detail="Project access denied")
    if write and project.owner_id != user_id and member.role not in {"owner", "editor"}:
        raise HTTPException(status_code=403, detail="Project write access required")
    return project
