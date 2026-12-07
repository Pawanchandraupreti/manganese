"""Shared structured agent contracts and execution records."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.analytical_tools.base import AnalyticalModel, ToolProvenance


EvidenceClass = Literal["input", "calculated", "retrieved", "assumption", "interpretation", "warning", "validation"]
AgentStatus = Literal["completed", "failed", "skipped"]


class AgentFinding(AnalyticalModel):
    evidence_class: EvidenceClass
    statement: str
    values: dict[str, Any] = Field(default_factory=dict)
    source_tool: str | None = None


class AgentInterpretation(AnalyticalModel):
    """Optional model-authored interpretation, kept separate from calculations."""

    evidence_class: Literal["interpretation"] = "interpretation"
    summary: str
    recommendations: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    cited_tool_names: list[str] = Field(default_factory=list)


class AgentToolCall(AnalyticalModel):
    tool_name: str
    status: Literal["completed", "failed"]
    input: dict[str, Any]
    output: dict[str, Any] | None = None
    provenance: ToolProvenance | None = None
    duration_ms: int
    error: str | None = None


class AgentExecution(AnalyticalModel):
    execution_id: str
    agent_id: str
    role: str
    status: AgentStatus
    started_at: datetime
    completed_at: datetime
    duration_ms: int
    output: dict[str, Any] | None = None
    tool_calls: list[AgentToolCall] = Field(default_factory=list)
    memory_context: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class AgentRunContext:
    """Per-run mutable trace state; agents remain safe to reuse concurrently."""

    def __init__(self, execution_id: str, project_id: str | None = None):
        self.execution_id = execution_id
        self.project_id = project_id
        self.project_memories: list[dict[str, Any]] = []
        self.tool_calls: list[AgentToolCall] = []
