import asyncio
import json
import math
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.dependencies import get_current_user
from app.agents.llm import LLMProvider
from app.database import Base, get_db
from app.knowledge.retrieval import embed_text, encode_embedding
from app.models import (
    AgentLog, AgentTask, ApiErrorEvent, Citation, DocumentChunk, DrillHole, GeologicalSample,
    KnowledgeDocument, LLMCall, MiningArea, Project, ProductionScenario, ToolExecution,
    User, ValidationResult, WorkflowExecution,
)
from app.observability.router import router as observability_router
from app.production.router import router as production_router
from app.reports.router import router as reports_router


def test_production_scenarios_reports_pdf_and_observability_are_project_scoped(tmp_path, monkeypatch):
    async def prepare():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'stage7.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        owner = User(id="stage7-owner", email="stage7@example.com", name="Owner", password_hash="x")
        outsider = User(id="stage7-outsider", email="outside-stage7@example.com", name="Outside", password_hash="x")
        async with factory() as db:
            project = Project(id="stage7-project", name="Manganese East", owner_id=owner.id,
                              description="East lens manganese geology and grade evidence.")
            hole = DrillHole(id="stage7-hole", project_id=project.id, name="DH-001", total_depth=30)
            doc = KnowledgeDocument(id="stage7-doc", project_id=project.id, name="East field report",
                                    file_type="txt", file_size=75, status="indexed",
                                    extra_metadata=json.dumps({"original_filename": "east-report.txt"}))
            source_text = "Manganese geology grade evidence for the east lens and pyrolusite."
            vector = json.loads(encode_embedding(embed_text(source_text)))
            chunk = DocumentChunk(id="stage7-chunk", document_id=doc.id, content=source_text,
                                  page_number=None, chunk_index=0,
                                  extra_metadata=json.dumps({"embedding": vector}))
            db.add_all([owner, outsider, project, hole, doc, chunk,
                        GeologicalSample(id="stage7-sample", drill_hole_id=hole.id,
                                         depth_from=5, depth_to=7, grade_mn=31.0)])
            await db.commit()
        return engine, factory, owner, outsider

    engine, factory, owner, outsider = asyncio.run(prepare())
    from app.config import settings
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    app = FastAPI()
    app.include_router(production_router)
    app.include_router(reports_router)
    app.include_router(observability_router)

    async def override_db():
        async with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    current_user = {"value": owner}
    app.dependency_overrides[get_current_user] = lambda: current_user["value"]
    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/projects/stage7-project/production/scenarios", json={
                "name": "Base case", "description": "Initial throughput scenario",
                "ore_resource_tonnes": 1_000_000, "nominal_capacity_t_per_year": 100_000,
                "availability_percent": 90, "utilization_percent": 80,
                "ore_grade_mn_percent": 30, "recovery_percent": 80,
            })
            assert created.status_code == 201
            scenario_id = created.json()["id"]
            assert created.json()["status"] == "draft"
            calculated = client.post(f"/api/v1/production/scenarios/{scenario_id}/calculate")
            assert calculated.status_code == 200
            result = calculated.json()["results"]
            assert result["result"]["effective_capacity_t_per_year"] == 72_000
            assert result["result"]["mine_life_years"] == 1_000_000 / 72_000
            assert result["provenance"]["result_kind"] == "calculated"
            assert "not a reserve classification" in result["provenance"]["assumptions"][-1]
            updated = client.patch(f"/api/v1/production/scenarios/{scenario_id}", json={
                "utilization_percent": 70,
            })
            assert updated.status_code == 200 and updated.json()["status"] == "draft"
            assert updated.json()["results"] is None
            calculated = client.post(f"/api/v1/production/scenarios/{scenario_id}/calculate")
            assert math.isclose(calculated.json()["results"]["result"]["effective_capacity_t_per_year"], 63_000)
            listed = client.get("/api/v1/projects/stage7-project/production/scenarios").json()
            assert len(listed) == 1 and listed[0]["id"] == scenario_id
            compared = client.post("/api/v1/projects/stage7-project/production/scenarios/compare", json={
                "scenarios": [
                    {"name": "A", "ore_resource_tonnes": 1000, "nominal_capacity_t_per_year": 100,
                     "availability_percent": 90, "utilization_percent": 80,
                     "ore_grade_mn_percent": 30, "recovery_percent": 80},
                    {"name": "B", "ore_resource_tonnes": 2000, "nominal_capacity_t_per_year": 100,
                     "availability_percent": 90, "utilization_percent": 80,
                     "ore_grade_mn_percent": 30, "recovery_percent": 80},
                ]
            })
            assert compared.status_code == 200 and len(compared.json()["results"]["scenarios"]) == 2

            current_user["value"] = outsider
            assert client.get(f"/api/v1/production/scenarios/{scenario_id}").status_code == 403
            assert client.post("/api/v1/projects/stage7-project/reports", json={}).status_code == 403
            current_user["value"] = owner

            async def add_execution_records():
                async with factory() as db:
                    now = datetime.now(timezone.utc)
                    workflow = WorkflowExecution(id="stage7-workflow", project_id="stage7-project",
                                                 workflow_type="reserve", status="completed",
                                                 started_at=now, completed_at=now)
                    task = AgentTask(id="stage7-task", workflow_id=workflow.id, agent_type="reserve_evidence",
                                     status="completed", attempt_count=2, duration_ms=120,
                                     output=json.dumps({"summary": "Assays summarized"}))
                    db.add_all([
                        workflow, task,
                        ToolExecution(id="stage7-tool", task_id=task.id, tool_name="reserve.grade_statistics",
                                      status="completed", duration_ms=18, tool_input="{}", tool_output="{}"),
                        AgentLog(id="stage7-log", task_id=task.id, level="info", message="Calculation completed"),
                        ValidationResult(id="stage7-validation", task_id=task.id,
                                         passed=2, failed=0, warnings=1, overall_status="warning", checks="[]"),
                        LLMCall(id="stage7-llm", project_id="stage7-project", provider="openai",
                                model="test-model", agent_id="reserve_evidence", status="completed",
                                duration_ms=80, input_tokens=120, output_tokens=24),
                        ApiErrorEvent(id="stage7-error", user_id=owner.id, project_id="stage7-project",
                                      method="GET", path="/api/v1/projects/stage7-project/missing",
                                      status_code=404),
                    ])
                    await db.commit()
            asyncio.run(add_execution_records())

            generated = client.post("/api/v1/projects/stage7-project/reports", json={
                "title": "Evidence review",
            })
            assert generated.status_code == 201
            report = generated.json()
            assert report["status"] == "ready"
            report_id = report["id"]
            content = report["content"]
            assert content["project_summary"]["geological_samples"] == 1
            assert content["geological_evidence"]["grade_statistics"]["mean_percent"] == 31
            assert math.isclose(
                content["production_scenarios"][0]["results"]["result"]["effective_capacity_t_per_year"],
                63_000,
            )
            assert content["citations"][0]["chunk_id"] == "stage7-chunk"
            assert content["assumptions"][-1]["source"] == "production scenario"
            pdf = client.get(f"/api/v1/reports/{report_id}/pdf")
            assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
            assert client.get("/api/v1/projects/stage7-project/reports").json()[0]["id"] == report_id

            summary = client.get("/api/v1/projects/stage7-project/observability/summary")
            assert summary.status_code == 200
            metrics = summary.json()
            assert metrics["workflow_executions"] == 1 and metrics["agent_retries"] == 1
            assert metrics["tool_executions"] == 1 and metrics["validation_warnings"] == 1
            assert metrics["llm_calls"] == 1 and metrics["llm_input_tokens"] == 120
            assert metrics["api_errors"] == 1
            assert len(client.get("/api/v1/projects/stage7-project/observability/agents").json()["agents"]) == 1
            assert len(client.get("/api/v1/projects/stage7-project/observability/tools").json()["tools"]) == 1
            assert len(client.get("/api/v1/projects/stage7-project/observability/logs").json()["logs"]) == 1
            assert client.get("/api/v1/projects/stage7-project/observability/llm-calls").json()["llm_calls"][0]["output_tokens"] == 24
            current_user["value"] = User(id=owner.id, email=owner.email, name=owner.name,
                                         password_hash=owner.password_hash, role="admin")
            assert client.get("/api/v1/observability/api-errors").json()["api_errors"][0]["status_code"] == 404
            current_user["value"] = owner
            assert client.delete(f"/api/v1/reports/{report_id}").status_code == 204
            assert client.delete(f"/api/v1/production/scenarios/{scenario_id}").status_code == 204
    finally:
        asyncio.run(engine.dispose())


def test_llm_provider_records_real_usage_and_api_error_middleware_persists_events(tmp_path, monkeypatch):
    from app.observability import service as observability_service
    from app import main as main_module

    llm_calls = []

    async def record_call(**values):
        llm_calls.append(values)

    provider = LLMProvider(provider="openai", api_key="test", model="test-model")
    provider._call_api = AsyncMock(return_value=('{"summary":"evidence checked"}', {
        "input_tokens": 15, "output_tokens": 6,
    }))
    monkeypatch.setattr(observability_service, "record_llm_call", record_call)
    result = asyncio.run(provider.generate_structured("Review evidence", project_id="project-telemetry",
                                                      agent_id="reserve_evidence"))
    assert result["summary"] == "evidence checked"
    assert llm_calls[0]["project_id"] == "project-telemetry"
    assert llm_calls[0]["input_tokens"] == 15 and llm_calls[0]["status"] == "completed"
    failing_provider = LLMProvider(provider="anthropic", model="test-model")
    try:
        asyncio.run(failing_provider.generate_structured(
            "Review evidence", project_id="project-telemetry", agent_id="reserve_evidence"
        ))
    except ValueError:
        pass
    else:
        raise AssertionError("Missing provider key should fail before issuing a request")
    assert llm_calls[-1]["status"] == "failed"
    assert llm_calls[-1]["input_tokens"] is None

    async def prepare():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'api-errors.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        return engine, async_sessionmaker(engine, expire_on_commit=False)

    engine, factory = asyncio.run(prepare())
    monkeypatch.setattr(main_module, "async_session", factory)
    app = FastAPI()
    app.middleware("http")(main_module.record_api_error_events)

    @app.get("/api/v1/projects/project-telemetry/missing")
    async def missing_resource():
        raise HTTPException(status_code=404, detail="Not found")

    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/projects/project-telemetry/missing").status_code == 404

        async def persisted_error():
            async with factory() as db:
                return (await db.execute(select(ApiErrorEvent))).scalars().first()

        row = asyncio.run(persisted_error())
        assert row.project_id == "project-telemetry" and row.status_code == 404
        assert row.method == "GET" and row.path.endswith("/missing")
    finally:
        asyncio.run(engine.dispose())
