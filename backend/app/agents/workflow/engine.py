"""Persistent DAG scheduler with bounded concurrency, retries, and checkpoints."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Awaitable, Callable
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.agent_models import AgentExecution, AgentToolCall
from app.agents.geospatial_agent import GeospatialAgent
from app.agents.llm import LLMProvider
from app.agents.orchestrator import OrchestratorAgent
from app.agents.production_agent import ProductionPlanningAgent
from app.agents.reserve_agent import ReserveEvidenceAgent
from app.agents.validation_agent import ValidationAgentInput, ValidationRiskAgent
from app.agents.workflow.models import TaskNode, WorkflowDefinition, WorkflowState, TaskState
from app.agents.workflow.websocket import workflow_connections
from app.database import async_session
from app.models.models import AgentLog, AgentTask, ToolExecution, ValidationResult, WorkflowExecution


logger = logging.getLogger(__name__)
TaskRunner = Callable[[dict[str, Any], dict[str, dict[str, Any]]], Awaitable[Any]]


class WorkflowEngine:
    """Run stored DAG definitions while persisting each meaningful transition."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession] = async_session,
                 runners: dict[str, TaskRunner] | None = None,
                 event_publisher=workflow_connections.publish):
        self.session_factory = session_factory
        self._uses_default_runners = runners is None
        self.runners = runners or _default_runners()
        self.event_publisher = event_publisher
        self._active: dict[str, asyncio.Task[None]] = {}
        self._cancelled: set[str] = set()

    async def create(self, project_id: str, user_id: str,
                     definition: WorkflowDefinition) -> WorkflowState:
        workflow_id = str(uuid4())
        now = datetime.now(timezone.utc)
        workflow = WorkflowExecution(
            id=workflow_id, project_id=project_id, workflow_type=definition.name,
            status="pending", request=definition.model_dump_json(),
        )
        tasks = [AgentTask(
            id=str(uuid4()), workflow_id=workflow_id, agent_type=node.agent_type,
            status="pending", input=json.dumps({"__workflow_task_id": node.task_id,
                                                 "payload": node.input_data}, ensure_ascii=False),
        ) for node in definition.nodes]
        async with self.session_factory() as session:
            session.add(workflow)
            session.add_all(tasks)
            await session.commit()
        await self._log(workflow_id, None, "info", f"Workflow created by user {user_id}.")
        return await self.get_state(workflow_id)

    def launch(self, workflow_id: str) -> None:
        existing = self._active.get(workflow_id)
        if existing and not existing.done():
            return
        self._cancelled.discard(workflow_id)
        task = asyncio.create_task(self.run(workflow_id), name=f"workflow:{workflow_id}")
        self._active[workflow_id] = task
        task.add_done_callback(lambda _: self._active.pop(workflow_id, None))

    async def shutdown(self) -> None:
        active = list(self._active.items())
        for workflow_id, task in active:
            self._cancelled.add(workflow_id)
            if not task.done():
                task.cancel()
        await asyncio.gather(*(task for _, task in active), return_exceptions=True)
        for workflow_id, _ in active:
            workflow = await self._get_workflow(workflow_id)
            if workflow is None:
                continue
            definition = WorkflowDefinition.model_validate_json(workflow.request or "{}")
            state = await self.get_state(workflow_id)
            nodes = {node.task_id: node for node in definition.nodes}
            for task_state in state.tasks:
                if task_state.status in {"pending", "ready", "retrying", "running", "cancelled"}:
                    await self._set_task(nodes[task_state.task_id], workflow_id, "ready",
                                         error="Recovered after graceful application shutdown.")
            await self._workflow_transition(workflow_id, "running", error="Execution interrupted by application shutdown; resuming on startup.")
            self._cancelled.discard(workflow_id)

    async def resume_incomplete(self) -> None:
        """Resume workflows left pending/running by a process restart."""
        async with self.session_factory() as session:
            workflow_ids = (await session.execute(select(WorkflowExecution.id).where(
                WorkflowExecution.status.in_(["pending", "running"])
            ))).scalars().all()
        for workflow_id in workflow_ids:
            self.launch(workflow_id)

    async def run(self, workflow_id: str) -> None:
        workflow = await self._get_workflow(workflow_id)
        if workflow is None:
            raise ValueError("Workflow does not exist")
        definition = WorkflowDefinition.model_validate_json(workflow.request or "{}")
        if workflow.status in {"completed", "failed", "cancelled"}:
            return
        await self._workflow_transition(workflow_id, "running", started_at=workflow.started_at or _now(), error=None)
        nodes = {node.task_id: node for node in definition.nodes}
        # Recover work interrupted by a process restart from its persisted retry count.
        recovered = await self.get_state(workflow_id)
        for task_state in recovered.tasks:
            if task_state.status == "running":
                await self._set_task(nodes[task_state.task_id], workflow_id, "ready",
                                     error="Recovered after an interrupted process run.")

        while True:
            if workflow_id in self._cancelled:
                await self._cancel_remaining(workflow_id)
                return
            state = await self.get_state(workflow_id)
            task_states = {task.task_id: task for task in state.tasks}
            finished = {"completed", "failed", "cancelled"}
            if all(task.status in finished for task in task_states.values()):
                failed = sum(task.status == "failed" for task in task_states.values())
                cancelled = sum(task.status == "cancelled" for task in task_states.values())
                final = "failed" if failed and failed == len(task_states) else "partial" if failed or cancelled else "completed"
                await self._workflow_transition(workflow_id, final, completed_at=_now())
                await self._publish(workflow_id)
                return

            outputs = {task_id: task.output or {} for task_id, task in task_states.items()
                       if task.status == "completed"}
            progressed = False
            for node in definition.nodes:
                current = task_states[node.task_id]
                if current.status not in {"pending", "ready", "retrying"}:
                    continue
                dependency_states = [task_states[dep].status for dep in node.depends_on]
                if any(status in {"failed", "cancelled"} for status in dependency_states):
                    await self._set_task(node, workflow_id, "cancelled", error="A dependency did not complete.")
                    progressed = True
                elif all(status == "completed" for status in dependency_states):
                    if node.requires_approval and current.status != "ready":
                        await self._set_task(node, workflow_id, "waiting_for_approval")
                        progressed = True
                    progressed = True

            state = await self.get_state(workflow_id)
            ready_nodes = [nodes[t.task_id] for t in state.tasks if t.status == "ready"]
            # Pending tasks whose dependencies are complete are made READY together.
            for node in definition.nodes:
                current = next(t for t in state.tasks if t.task_id == node.task_id)
                if current.status == "pending" and all(
                    next(t for t in state.tasks if t.task_id == dep).status == "completed"
                    for dep in node.depends_on
                ) and not node.requires_approval:
                    await self._set_task(node, workflow_id, "ready")
                    progressed = True
            if not ready_nodes:
                state = await self.get_state(workflow_id)
                ready_nodes = [nodes[t.task_id] for t in state.tasks if t.status == "ready"]
            if ready_nodes:
                batch = ready_nodes[:definition.max_concurrency]
                results = await asyncio.gather(*(
                    self._execute_node(workflow_id, node, outputs, task_states[node.task_id].attempt_count)
                    for node in batch
                ), return_exceptions=True)
                for node, result in zip(batch, results, strict=True):
                    if isinstance(result, Exception):
                        logger.exception("Workflow task %s escaped runner", node.task_id, exc_info=result)
                        await self._set_task(node, workflow_id, "failed", error="Task execution failed unexpectedly.")
                continue
            if not progressed:
                if any(task.status == "waiting_for_approval" for task in task_states.values()):
                    await self._workflow_transition(workflow_id, "waiting_for_approval")
                    await self._publish(workflow_id)
                    return
                # A valid acyclic definition should always have a runnable node,
                # approval checkpoint, or terminal state.
                await self._workflow_transition(workflow_id, "failed", error="Workflow scheduler made no progress.",
                                                completed_at=_now())
                await self._log(workflow_id, None, "error", "Scheduler stopped because no runnable task was found.")
                await self._publish(workflow_id)
                return

    async def _execute_node(self, workflow_id: str, node: TaskNode,
                            dependency_outputs: dict[str, dict[str, Any]], attempts: int) -> None:
        task_row = await self._get_task(workflow_id, node.task_id)
        if task_row is None:
            return
        agent_input = _resolve_refs(node.input_data, dependency_outputs)
        timer = perf_counter()
        last_error = "Task failed."
        for attempt in range(attempts, node.max_retries + 1):
            if workflow_id in self._cancelled:
                await self._set_task(node, workflow_id, "cancelled", error="Workflow cancellation requested.")
                return
            status = "running" if attempt == 0 else "retrying"
            await self._set_task(node, workflow_id, status, attempt_count=attempt + 1,
                                 started_at=_now(), input_data=agent_input)
            try:
                runner = self.runners.get(node.agent_type)
                if runner is None:
                    raise ValueError(f"No runner registered for agent type {node.agent_type!r}")
                if self._uses_default_runners:
                    workflow = await self._get_workflow(workflow_id)
                    project_id = workflow.project_id if workflow else None
                    result = await asyncio.wait_for(
                        runner(agent_input, dependency_outputs, project_id=project_id),
                        timeout=node.timeout_seconds,
                    )
                else:
                    result = await asyncio.wait_for(runner(agent_input, dependency_outputs),
                                                    timeout=node.timeout_seconds)
                execution = result if isinstance(result, AgentExecution) else None
                tool_calls = execution.tool_calls if execution else []
                await self._persist_tool_calls(task_row.id, tool_calls)
                await self._validation_checkpoint(task_row.id, tool_calls)
                if execution is not None and execution.status != "completed":
                    raise RuntimeError("; ".join(execution.errors) or "Agent execution failed")
                output = execution.output if execution else _dump_result(result)
                if execution is not None and execution.memory_context:
                    output = {**(output or {}), "project_memory_context": execution.memory_context}
                await self._set_task(node, workflow_id, "completed", output=output,
                                     attempt_count=attempt + 1,
                                     duration_ms=round((perf_counter() - timer) * 1000), completed_at=_now())
                return
            except asyncio.TimeoutError:
                last_error = f"Task exceeded its {node.timeout_seconds:g}s timeout."
            except asyncio.CancelledError:
                await self._set_task(node, workflow_id, "cancelled", error="Task execution was cancelled.",
                                     completed_at=_now())
                raise
            except Exception as exc:
                last_error = str(exc)[:2000] or type(exc).__name__
                logger.exception("Workflow %s task %s attempt %d failed", workflow_id, node.task_id, attempt + 1)
            await self._log(workflow_id, node.task_id, "warning",
                             f"Attempt {attempt + 1} failed: {last_error}")
        await self._set_task(node, workflow_id, "failed", error=last_error,
                             attempt_count=node.max_retries + 1,
                             duration_ms=round((perf_counter() - timer) * 1000), completed_at=_now())

    async def cancel(self, workflow_id: str) -> WorkflowState:
        state = await self.get_state(workflow_id)
        if state.status in {"completed", "partial", "failed", "cancelled"}:
            raise ValueError(f"Cannot cancel a terminal workflow ({state.status}).")
        self._cancelled.add(workflow_id)
        active = self._active.get(workflow_id)
        if active and not active.done():
            active.cancel()
            await asyncio.gather(active, return_exceptions=True)
        await self._cancel_remaining(workflow_id)
        await self._workflow_transition(workflow_id, "cancelled", completed_at=_now())
        await self._log(workflow_id, None, "warning", "Workflow cancellation requested by user.")
        await self._publish(workflow_id)
        return await self.get_state(workflow_id)

    async def approve(self, workflow_id: str, task_id: str, approved: bool, comment: str | None = None) -> WorkflowState:
        node = await self._task_node(workflow_id, task_id)
        row = await self._get_task(workflow_id, task_id)
        if node is None or row is None or row.status != "waiting_for_approval":
            raise ValueError("Task is not waiting for approval")
        if approved:
            await self._set_task(node, workflow_id, "ready")
            await self._log(workflow_id, task_id, "info", f"Approval granted. {comment or ''}".strip())
            await self._workflow_transition(workflow_id, "running")
            self.launch(workflow_id)
        else:
            await self._set_task(node, workflow_id, "failed", error=comment or "Approval was declined.",
                                 completed_at=_now())
            await self._log(workflow_id, task_id, "warning", "Approval declined; dependent tasks will not run.")
            self.launch(workflow_id)
        await self._publish(workflow_id)
        return await self.get_state(workflow_id)

    async def get_state(self, workflow_id: str) -> WorkflowState:
        async with self.session_factory() as session:
            workflow = await session.get(WorkflowExecution, workflow_id)
            if workflow is None:
                raise ValueError("Workflow does not exist")
            definition = WorkflowDefinition.model_validate_json(workflow.request or "{}")
            rows = (await session.execute(select(AgentTask).where(AgentTask.workflow_id == workflow_id))).scalars().all()
            task_defs = {node.task_id: node for node in definition.nodes}
            # The existing schema's agent_tasks IDs are independent of DAG task IDs;
            # the stable task ID is stored in the task's JSON input envelope.
            state_tasks = []
            for row in rows:
                stored = _load_json(row.input, {})
                task_id = stored.get("__workflow_task_id") or row.id
                node = task_defs.get(task_id)
                state_tasks.append(TaskState(
                    task_id=task_id, agent_type=row.agent_type, status=_safe_task_status(row.status),
                    depends_on=node.depends_on if node else [],
                    attempt_count=_attempt_count(row), input_data=_stored_payload(row.input),
                    output=_load_json(row.output), error=row.error,
                    started_at=_iso(row.started_at), completed_at=_iso(row.completed_at),
                    duration_ms=row.duration_ms,
                ))
            return WorkflowState(
                workflow_id=workflow.id, name=workflow.workflow_type,
                status=_safe_workflow_status(workflow.status), tasks=sorted(state_tasks, key=lambda t: t.task_id),
                result=_load_json(workflow.result), error=workflow.error,
                started_at=_iso(workflow.started_at), completed_at=_iso(workflow.completed_at),
            )

    async def _task_node(self, workflow_id: str, task_id: str) -> TaskNode | None:
        workflow = await self._get_workflow(workflow_id)
        if workflow is None:
            return None
        definition = WorkflowDefinition.model_validate_json(workflow.request or "{}")
        return next((node for node in definition.nodes if node.task_id == task_id), None)

    async def _set_task(self, node: TaskNode, workflow_id: str, status: str, **values: Any) -> None:
        async with self.session_factory() as session:
            row = (await session.execute(select(AgentTask).where(
                AgentTask.workflow_id == workflow_id,
                AgentTask.agent_type == node.agent_type,
            ))).scalars().all()
            task = next((item for item in row if _stored_task_id(item.input) == node.task_id), None)
            if task is None:
                raise ValueError(f"Persisted task {node.task_id!r} not found")
            task.status = status
            if "output" in values:
                task.output = json.dumps(values["output"], ensure_ascii=False)
            if "error" in values:
                task.error = values["error"]
            if "started_at" in values:
                task.started_at = values["started_at"]
            if "completed_at" in values:
                task.completed_at = values["completed_at"]
            if "duration_ms" in values:
                task.duration_ms = values["duration_ms"]
            if "attempt_count" in values:
                task.attempt_count = values["attempt_count"]
            if "input_data" in values:
                task.input = json.dumps({"__workflow_task_id": node.task_id,
                                         "payload": values["input_data"]}, ensure_ascii=False)
            await session.commit()
        await self._log(workflow_id, node.task_id, "info", f"Task state changed to {status}.")
        await self._publish(workflow_id)

    async def _workflow_transition(self, workflow_id: str, status: str, **values: Any) -> None:
        async with self.session_factory() as session:
            workflow = await session.get(WorkflowExecution, workflow_id)
            if workflow is None:
                raise ValueError("Workflow does not exist")
            workflow.status = status
            if "started_at" in values and workflow.started_at is None:
                workflow.started_at = values["started_at"]
            if "completed_at" in values:
                workflow.completed_at = values["completed_at"]
            if "error" in values:
                workflow.error = values["error"]
            if status in {"completed", "partial", "failed", "cancelled"}:
                rows = (await session.execute(select(AgentTask).where(AgentTask.workflow_id == workflow_id))).scalars().all()
                workflow.result = json.dumps({"tasks": {
                    _stored_task_id(task.input) or task.id: _load_json(task.output) for task in rows
                }}, ensure_ascii=False)
            await session.commit()
        await self._publish(workflow_id)

    async def _cancel_remaining(self, workflow_id: str) -> None:
        async with self.session_factory() as session:
            rows = (await session.execute(select(AgentTask).where(
                AgentTask.workflow_id == workflow_id,
                AgentTask.status.in_(["pending", "ready", "retrying", "waiting_for_approval", "running"]),
            ))).scalars().all()
            for row in rows:
                row.status = "cancelled"
                row.error = "Workflow was cancelled."
                row.completed_at = _now()
            await session.commit()

    async def _persist_tool_calls(self, task_id: str, tool_calls: list[AgentToolCall]) -> None:
        if not tool_calls:
            return
        async with self.session_factory() as session:
            session.add_all([ToolExecution(
                id=str(uuid4()), task_id=task_id, tool_name=call.tool_name,
                tool_input=json.dumps(call.input, ensure_ascii=False),
                tool_output=json.dumps(call.output, ensure_ascii=False) if call.output is not None else call.error,
                duration_ms=call.duration_ms, status=call.status,
            ) for call in tool_calls])
            await session.commit()

    async def _validation_checkpoint(self, task_id: str, tool_calls: list[AgentToolCall]) -> None:
        if not tool_calls:
            return
        report = await ValidationRiskAgent().run(ValidationAgentInput(tool_calls=tool_calls))
        output = report.output or {}
        async with self.session_factory() as session:
            session.add(ValidationResult(
                id=str(uuid4()), task_id=task_id,
                checks=json.dumps(output.get("checks", []), ensure_ascii=False),
                passed=output.get("checks_passed", 0), failed=output.get("checks_failed", 0),
                warnings=output.get("warnings", 0), overall_status=output.get("overall_status", "failed"),
            ))
            await session.commit()

    async def _log(self, workflow_id: str, task_id: str | None, level: str, message: str) -> None:
        async with self.session_factory() as session:
            rows = (await session.execute(select(AgentTask).where(
                AgentTask.workflow_id == workflow_id
            ))).scalars().all()
            if not rows:
                return
            task_row = next((row for row in rows if row.id == task_id or _stored_task_id(row.input) == task_id), None)
            if task_row is None and task_id is None:
                task_row = rows[0]
            if task_row is None:
                logger.warning("Cannot associate workflow log with task workflow=%s task=%s", workflow_id, task_id)
                return
            session.add(AgentLog(id=str(uuid4()), task_id=task_row.id, level=level, message=message))
            await session.commit()

    async def _publish(self, workflow_id: str) -> None:
        try:
            state = await self.get_state(workflow_id)
            await self.event_publisher(workflow_id, {"type": "state", "state": state.model_dump(mode="json")})
        except Exception:
            logger.exception("Failed to publish workflow state %s", workflow_id)

    async def _get_workflow(self, workflow_id: str) -> WorkflowExecution | None:
        async with self.session_factory() as session:
            return await session.get(WorkflowExecution, workflow_id)

    async def _get_task(self, workflow_id: str, task_id: str) -> AgentTask | None:
        async with self.session_factory() as session:
            rows = (await session.execute(select(AgentTask).where(
                AgentTask.workflow_id == workflow_id,
            ))).scalars().all()
            return next((row for row in rows if _stored_task_id(row.input) == task_id), None)


def _default_runners() -> dict[str, TaskRunner]:
    provider = LLMProvider()
    agents = {
        "geospatial_analyst": GeospatialAgent(provider),
        "reserve_evidence": ReserveEvidenceAgent(provider),
        "production_planning": ProductionPlanningAgent(provider),
        "validation_risk": ValidationRiskAgent(provider),
        "orchestrator": OrchestratorAgent(provider),
    }

    async def run_agent(agent, payload: dict[str, Any], _dependencies: dict[str, dict[str, Any]],
                        *, project_id: str | None = None) -> AgentExecution:
        return await agent.run(payload, project_id=project_id)
    return {name: (lambda payload, deps, agent=agent, *, project_id=None:
                   run_agent(agent, payload, deps, project_id=project_id))
            for name, agent in agents.items()}


def _resolve_refs(value: Any, outputs: dict[str, dict[str, Any]]) -> Any:
    if isinstance(value, dict):
        if set(value) == {"$ref"}:
            parts = value["$ref"].split(".")
            if parts[0] not in outputs:
                raise ValueError(f"Dependency output {parts[0]!r} is not available")
            result: Any = outputs[parts[0]]
            for part in parts[1:]:
                if not isinstance(result, dict) or part not in result:
                    raise ValueError(f"Dependency reference {value['$ref']!r} could not be resolved")
                result = result[part]
            return result
        return {key: _resolve_refs(item, outputs) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve_refs(item, outputs) for item in value]
    return value


def _dump_result(value: Any) -> dict[str, Any]:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return value
    raise TypeError("Workflow task runners must return a dictionary, Pydantic model, or AgentExecution")


def _load_json(value: str | None, default: Any = None) -> Any:
    if value is None:
        return default
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return default


def _stored_task_id(value: str | None) -> str | None:
    parsed = _load_json(value, {}) or {}
    return parsed.get("__workflow_task_id")


def _stored_payload(value: str | None) -> dict[str, Any] | None:
    parsed = _load_json(value, {}) or {}
    return parsed.get("payload", parsed)


def _attempt_count(task: AgentTask) -> int:
    return int(task.attempt_count or 0)


def _safe_task_status(value: str) -> str:
    allowed = {"pending", "ready", "running", "completed", "failed", "cancelled", "retrying", "waiting_for_approval"}
    return value if value in allowed else "failed"


def _safe_workflow_status(value: str) -> str:
    allowed = {"pending", "running", "completed", "partial", "failed", "cancelled", "waiting_for_approval"}
    return value if value in allowed else "failed"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _now() -> datetime:
    return datetime.now(timezone.utc)
