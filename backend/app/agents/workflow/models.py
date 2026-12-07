"""Validated workflow definitions and public execution-state contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from app.analytical_tools.base import AnalyticalModel


WorkflowTaskStatus = Literal[
    "pending", "ready", "running", "completed", "failed", "cancelled",
    "retrying", "waiting_for_approval",
]
WorkflowStatus = Literal[
    "pending", "running", "completed", "partial", "failed", "cancelled", "waiting_for_approval",
]
AgentType = Literal[
    "geospatial_analyst", "reserve_evidence", "production_planning", "validation_risk", "orchestrator",
]


class TaskNode(AnalyticalModel):
    task_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_.-]+$")
    agent_type: AgentType
    input_data: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    max_retries: int = Field(default=0, ge=0, le=5)
    timeout_seconds: float = Field(default=120, gt=0, le=3600)
    requires_approval: bool = False


class WorkflowDefinition(AnalyticalModel):
    name: str = Field(min_length=1, max_length=100)
    nodes: list[TaskNode] = Field(min_length=1, max_length=100)
    max_concurrency: int = Field(default=8, ge=1, le=32)

    @model_validator(mode="after")
    def validate_graph(self) -> "WorkflowDefinition":
        node_ids = [node.task_id for node in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("Workflow task_id values must be unique")
        known = set(node_ids)
        for node in self.nodes:
            if node.task_id in node.depends_on:
                raise ValueError(f"Task {node.task_id!r} cannot depend on itself")
            missing = set(node.depends_on) - known
            if missing:
                raise ValueError(f"Task {node.task_id!r} depends on unknown tasks: {sorted(missing)}")
            if len(node.depends_on) != len(set(node.depends_on)):
                raise ValueError(f"Task {node.task_id!r} contains duplicate dependencies")

        remaining = {node.task_id: set(node.depends_on) for node in self.nodes}
        resolved: set[str] = set()
        while remaining:
            ready = {task_id for task_id, deps in remaining.items() if deps <= resolved}
            if not ready:
                raise ValueError("Workflow dependencies must form an acyclic graph")
            resolved.update(ready)
            for task_id in ready:
                remaining.pop(task_id)
        return self


class TaskState(AnalyticalModel):
    task_id: str
    agent_type: str
    status: WorkflowTaskStatus
    depends_on: list[str] = Field(default_factory=list)
    attempt_count: int = 0
    input_data: dict[str, Any] | None = None
    output: dict[str, Any] | None = None
    error: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    duration_ms: int | None = None


class WorkflowState(AnalyticalModel):
    workflow_id: str
    name: str
    status: WorkflowStatus
    tasks: list[TaskState]
    result: dict[str, Any] | None = None
    error: str | None = None
    started_at: str | None = None
    completed_at: str | None = None


class WorkflowCreateRequest(AnalyticalModel):
    definition: WorkflowDefinition


class ApprovalRequest(AnalyticalModel):
    approved: bool
    comment: str | None = Field(default=None, max_length=2000)
