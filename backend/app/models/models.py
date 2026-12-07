"""SQLAlchemy ORM models for the Manganese Intelligence platform.

Uses async SQLAlchemy with aiosqlite. All UUID columns use String(36) for
SQLite compatibility, JSON-like columns use Text, and enum-like columns use
String with Python-side validation.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator
from app.database import Base


def _uuid() -> str:
    """Generate a new UUID4 string."""
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Store UTC wall time in naive DB columns and restore aware UTC on reads.

    Existing SQLite/PostgreSQL schemas use TIMESTAMP WITHOUT TIME ZONE. Keeping
    that storage type avoids a migration while making aware application values
    portable across both dialects.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Users & Auth
# ---------------------------------------------------------------------------

class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="user", nullable=False)  # admin | user
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, onupdate=_utcnow, nullable=False)

    # relationships
    owned_projects: Mapped[list["Project"]] = relationship(back_populates="owner", lazy="selectin")
    memberships: Mapped[list["ProjectMember"]] = relationship(back_populates="user", lazy="selectin")
    audit_logs: Mapped[list["AuditLog"]] = relationship(back_populates="user", lazy="selectin")


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)  # active | archived
    config: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON stored as text
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, onupdate=_utcnow, nullable=False)

    # relationships
    owner: Mapped["User"] = relationship(back_populates="owned_projects", lazy="selectin")
    members: Mapped[list["ProjectMember"]] = relationship(back_populates="project", lazy="selectin")
    mining_areas: Mapped[list["MiningArea"]] = relationship(back_populates="project", lazy="selectin")
    datasets: Mapped[list["Dataset"]] = relationship(back_populates="project", lazy="selectin")
    geological_formations: Mapped[list["GeologicalFormation"]] = relationship(back_populates="project", lazy="selectin")
    drill_holes: Mapped[list["DrillHole"]] = relationship(back_populates="project", lazy="selectin")
    spatial_layers: Mapped[list["SpatialLayer"]] = relationship(back_populates="project", lazy="selectin")
    reserve_assessments: Mapped[list["ReserveAssessment"]] = relationship(back_populates="project", lazy="selectin")
    production_scenarios: Mapped[list["ProductionScenario"]] = relationship(back_populates="project", lazy="selectin")
    workflow_executions: Mapped[list["WorkflowExecution"]] = relationship(back_populates="project", lazy="selectin")
    knowledge_documents: Mapped[list["KnowledgeDocument"]] = relationship(back_populates="project", lazy="selectin")
    project_memories: Mapped[list["ProjectMemory"]] = relationship(back_populates="project", lazy="selectin")
    reports: Mapped[list["Report"]] = relationship(back_populates="project", lazy="selectin")


class ProjectMember(Base):
    __tablename__ = "project_members"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # owner | editor | viewer

    # relationships
    project: Mapped["Project"] = relationship(back_populates="members", lazy="selectin")
    user: Mapped["User"] = relationship(back_populates="memberships", lazy="selectin")


# ---------------------------------------------------------------------------
# Geospatial / Mining Domain
# ---------------------------------------------------------------------------

class MiningArea(Base):
    __tablename__ = "mining_areas"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    boundary_geojson: Mapped[str | None] = mapped_column(Text, nullable=True)
    area_sq_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    extra_metadata: Mapped[str | None] = mapped_column("metadata", Text, nullable=True)

    project: Mapped["Project"] = relationship(back_populates="mining_areas", lazy="selectin")


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # geojson|csv|shapefile|geotiff|kml|excel
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="uploaded", nullable=False)  # uploaded|processing|ready|error
    extra_metadata: Mapped[str | None] = mapped_column("metadata", Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="datasets", lazy="selectin")


class GeologicalFormation(Base):
    __tablename__ = "geological_formations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    formation_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    geometry_geojson: Mapped[str | None] = mapped_column(Text, nullable=True)
    properties: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship(back_populates="geological_formations", lazy="selectin")


class DrillHole(Base):
    __tablename__ = "drill_holes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    collar_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    collar_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    collar_elevation: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_depth: Mapped[float | None] = mapped_column(Float, nullable=True)
    azimuth: Mapped[float | None] = mapped_column(Float, nullable=True)
    dip: Mapped[float | None] = mapped_column(Float, nullable=True)
    extra_metadata: Mapped[str | None] = mapped_column("metadata", Text, nullable=True)

    project: Mapped["Project"] = relationship(back_populates="drill_holes", lazy="selectin")
    samples: Mapped[list["GeologicalSample"]] = relationship(back_populates="drill_hole", lazy="selectin")


class GeologicalSample(Base):
    __tablename__ = "geological_samples"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    drill_hole_id: Mapped[str] = mapped_column(String(36), ForeignKey("drill_holes.id"), nullable=False)
    depth_from: Mapped[float | None] = mapped_column(Float, nullable=True)
    depth_to: Mapped[float | None] = mapped_column(Float, nullable=True)
    grade_mn: Mapped[float | None] = mapped_column(Float, nullable=True)
    grade_fe: Mapped[float | None] = mapped_column(Float, nullable=True)
    grade_sio2: Mapped[float | None] = mapped_column(Float, nullable=True)
    grade_al2o3: Mapped[float | None] = mapped_column(Float, nullable=True)
    sample_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    extra_metadata: Mapped[str | None] = mapped_column("metadata", Text, nullable=True)

    drill_hole: Mapped["DrillHole"] = relationship(back_populates="samples", lazy="selectin")


class SpatialLayer(Base):
    __tablename__ = "spatial_layers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    layer_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    geojson: Mapped[str | None] = mapped_column(Text, nullable=True)
    style: Mapped[str | None] = mapped_column(Text, nullable=True)
    visible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    order: Mapped[int | None] = mapped_column(Integer, nullable=True)

    project: Mapped["Project"] = relationship(back_populates="spatial_layers", lazy="selectin")


# ---------------------------------------------------------------------------
# Reserve & Production
# ---------------------------------------------------------------------------

class ReserveAssessment(Base):
    __tablename__ = "reserve_assessments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    methodology: Mapped[str | None] = mapped_column(String(100), nullable=True)
    evidence_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    resource_estimate: Mapped[str | None] = mapped_column(Text, nullable=True)
    assumptions: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="reserve_assessments", lazy="selectin")


class ProductionScenario(Base):
    __tablename__ = "production_scenarios"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    parameters: Mapped[str | None] = mapped_column(Text, nullable=True)
    results: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)  # draft|calculated|validated
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="production_scenarios", lazy="selectin")


# ---------------------------------------------------------------------------
# Workflow / Agent Execution
# ---------------------------------------------------------------------------

class WorkflowExecution(Base):
    __tablename__ = "workflow_executions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    workflow_type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)  # pending|running|waiting_for_approval|completed|partial|failed|cancelled
    request: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship(back_populates="workflow_executions", lazy="selectin")
    tasks: Mapped[list["AgentTask"]] = relationship(back_populates="workflow", lazy="selectin")


class AgentTask(Base):
    __tablename__ = "agent_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workflow_id: Mapped[str] = mapped_column(String(36), ForeignKey("workflow_executions.id"), nullable=False)
    agent_type: Mapped[str] = mapped_column(String(30), nullable=False)  # orchestrator|geospatial|reserve|production|validation
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)  # pending|ready|running|retrying|waiting_for_approval|completed|failed|cancelled
    input: Mapped[str | None] = mapped_column(Text, nullable=True)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    workflow: Mapped["WorkflowExecution"] = relationship(back_populates="tasks", lazy="selectin")
    tool_executions: Mapped[list["ToolExecution"]] = relationship(back_populates="task", lazy="selectin")
    validation_results: Mapped[list["ValidationResult"]] = relationship(back_populates="task", lazy="selectin")
    citations: Mapped[list["Citation"]] = relationship(back_populates="task", lazy="selectin")
    logs: Mapped[list["AgentLog"]] = relationship(back_populates="task", lazy="selectin")


class ToolExecution(Base):
    __tablename__ = "tool_executions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_tasks.id"), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    tool_input: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)

    task: Mapped["AgentTask"] = relationship(back_populates="tool_executions", lazy="selectin")


class ValidationResult(Base):
    __tablename__ = "validation_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_tasks.id"), nullable=False)
    checks: Mapped[str | None] = mapped_column(Text, nullable=True)
    passed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    warnings: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overall_status: Mapped[str | None] = mapped_column(String(20), nullable=True)

    task: Mapped["AgentTask"] = relationship(back_populates="validation_results", lazy="selectin")


# ---------------------------------------------------------------------------
# Knowledge / RAG
# ---------------------------------------------------------------------------

class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="uploaded", nullable=False)  # uploaded|processing|indexed|error
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extra_metadata: Mapped[str | None] = mapped_column("metadata", Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="knowledge_documents", lazy="selectin")
    chunks: Mapped[list["DocumentChunk"]] = relationship(back_populates="document", lazy="selectin")


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_documents.id"), nullable=False)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    extra_metadata: Mapped[str | None] = mapped_column("metadata", Text, nullable=True)

    document: Mapped["KnowledgeDocument"] = relationship(back_populates="chunks", lazy="selectin")
    citations: Mapped[list["Citation"]] = relationship(back_populates="chunk", lazy="selectin")


class ProjectMemory(Base):
    __tablename__ = "project_memories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    memory_type: Mapped[str] = mapped_column(String(32), nullable=False)  # objective|finding|assumption|decision|risk|issue|scenario|geological_observation
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    agent_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="project_memories", lazy="selectin")


class Citation(Base):
    __tablename__ = "citations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    chunk_id: Mapped[str] = mapped_column(String(36), ForeignKey("document_chunks.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_tasks.id"), nullable=False)
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)

    chunk: Mapped["DocumentChunk"] = relationship(back_populates="citations", lazy="selectin")
    task: Mapped["AgentTask"] = relationship(back_populates="citations", lazy="selectin")


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

class Report(Base):
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    report_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="generating", nullable=False)  # generating|ready|error
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="reports", lazy="selectin")


# ---------------------------------------------------------------------------
# Logging & Audit
# ---------------------------------------------------------------------------

class AgentLog(Base):
    __tablename__ = "agent_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_tasks.id"), nullable=False)
    level: Mapped[str] = mapped_column(String(10), nullable=False)  # debug|info|warning|error
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    extra_metadata: Mapped[str | None] = mapped_column("metadata", Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)

    task: Mapped["AgentTask"] = relationship(back_populates="logs", lazy="selectin")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)

    user: Mapped["User"] = relationship(back_populates="audit_logs", lazy="selectin")


class LLMCall(Base):
    __tablename__ = "llm_calls"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    agent_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)


class ApiErrorEvent(Base):
    __tablename__ = "api_error_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    project_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, nullable=False)
