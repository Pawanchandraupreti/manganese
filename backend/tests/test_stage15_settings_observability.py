"""Secret-safe runtime settings and project-scoped observability APIs."""

import asyncio
from datetime import datetime, timezone

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.auth.dependencies import get_current_user
from app.auth.router import router as auth_router
from app.database import Base, get_db
from app.models import (AgentLog, AgentTask, ApiErrorEvent, LLMCall, Project, ToolExecution,
                        User, ValidationResult, WorkflowExecution)
from app.observability.router import router as observability_router
from app.settings.router import router as settings_router


def test_runtime_settings_hide_credentials_and_observability_is_project_scoped(tmp_path):
    async def prepare():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'stage15.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        owner = User(id="stage15-owner", email="stage15@example.com", name="Original Name", password_hash="hash")
        project = Project(id="stage15-project", name="Stage 15", owner_id=owner.id)
        async with factory() as session:
            session.add_all([owner, project])
            await session.flush()
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            workflow = WorkflowExecution(id="stage15-workflow", project_id=project.id, workflow_type="review",
                                         status="completed", started_at=now, completed_at=now)
            session.add(workflow)
            await session.flush()
            task = AgentTask(id="stage15-task", workflow_id=workflow.id, agent_type="reserve_evidence",
                             status="completed", attempt_count=2, duration_ms=145, started_at=now,
                             completed_at=now, input="{}", output="{}")
            session.add(task)
            await session.flush()
            session.add_all([
                AgentLog(id="stage15-log", task_id=task.id, level="warning", message="Evidence is incomplete."),
                ToolExecution(id="stage15-tool", task_id=task.id, tool_name="reserve.grade_statistics",
                              status="completed", duration_ms=12, tool_input='{"grades_mn_percent":[32]}',
                              tool_output='{"sample_count":1}'),
                ValidationResult(id="stage15-validation", task_id=task.id, overall_status="warning",
                                 passed=1, failed=0, warnings=1, checks='[{"severity":"warning","statement":"Check evidence."}]'),
                ApiErrorEvent(id="stage15-error", user_id=owner.id, project_id=project.id,
                              method="POST", path="/api/v1/projects/stage15-project/workflows",
                              status_code=422, created_at=now),
                LLMCall(id="stage15-llm", project_id=project.id, provider="demo", model="none",
                        agent_id="reserve_evidence", status="completed", duration_ms=3,
                        input_tokens=10, output_tokens=4, created_at=now),
            ])
            await session.commit()
        return engine, factory, owner

    engine, factory, owner = asyncio.run(prepare())
    app = FastAPI()
    app.include_router(auth_router)
    app.include_router(settings_router)
    app.include_router(observability_router)

    async def override_db():
        async with factory() as session:
            yield session

    async def current_user(db: AsyncSession = Depends(get_db)):
        return await db.get(User, owner.id)

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = current_user
    try:
        with TestClient(app) as client:
            runtime = client.get("/api/v1/settings/runtime")
            assert runtime.status_code == 200
            config = runtime.json()
            assert config["application"]["database_backend"] == "sqlite"
            assert config["llm"]["provider"]
            assert isinstance(config["llm"]["api_key_configured"], bool)
            serialized = runtime.text.lower()
            assert "secret_key" not in serialized and "database_url" not in serialized and "api_key\"" not in serialized

            changed = client.patch("/api/v1/auth/me", json={"name": "  Updated Name  "})
            assert changed.status_code == 200
            assert changed.json()["name"] == "Updated Name"
            assert client.get("/api/v1/auth/me").json()["name"] == "Updated Name"
            assert client.patch("/api/v1/auth/me", json={"name": "   "}).status_code == 422

            summary = client.get("/api/v1/projects/stage15-project/observability/summary")
            assert summary.status_code == 200
            assert summary.json()["workflow_executions"] == 1
            assert summary.json()["agent_retries"] == 1
            assert summary.json()["tool_executions"] == 1
            assert summary.json()["llm_input_tokens"] == 10
            validations = client.get("/api/v1/projects/stage15-project/observability/validations")
            assert validations.status_code == 200
            assert validations.json()["validations"][0]["warnings"] == 1
            errors = client.get("/api/v1/projects/stage15-project/observability/api-errors")
            assert errors.status_code == 200
            assert errors.json()["api_errors"][0]["status_code"] == 422
            tools = client.get("/api/v1/projects/stage15-project/observability/tools")
            assert tools.json()["tools"][0]["input"] == {"grades_mn_percent": [32]}
            logs = client.get("/api/v1/projects/stage15-project/observability/logs")
            assert logs.json()["logs"][0]["message"] == "Evidence is incomplete."
            llm = client.get("/api/v1/projects/stage15-project/observability/llm-calls")
            assert llm.json()["llm_calls"][0]["output_tokens"] == 4
    finally:
        asyncio.run(engine.dispose())
