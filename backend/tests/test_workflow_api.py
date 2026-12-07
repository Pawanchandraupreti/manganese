import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agents.workflow import router as workflow_router_module
from app.agents.workflow.engine import WorkflowEngine
from app.auth.dependencies import get_current_user
from app.auth.service import create_access_token
from app.database import Base, get_db
from app.models import Project, User


def test_authenticated_workflow_api_approval_status_history_and_websocket_reconnect(tmp_path, monkeypatch):
    async def prepare():
        db_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'api.db'}")
        async with db_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            user = User(id="api-user", email="api@example.com", name="API", password_hash="x")
            project = Project(id="api-project", name="API workflow", owner_id=user.id)
            session.add_all([user, project])
            await session.commit()
        return db_engine, factory, user

    db_engine, factory, user = asyncio.run(prepare())
    invoked = []

    async def runner(payload, _dependencies):
        invoked.append(payload)
        return {"result": "finished"}

    workflow_engine = WorkflowEngine(factory, {"reserve_evidence": runner})
    monkeypatch.setattr(workflow_router_module, "workflow_engine", workflow_engine)
    monkeypatch.setattr(workflow_router_module, "async_session", factory)
    app = FastAPI()
    app.include_router(workflow_router_module.router)

    async def override_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user.id, "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}

    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/projects/api-project/workflows", headers=headers, json={
                "definition": {"name": "approval-api", "nodes": [
                    {"task_id": "review", "agent_type": "reserve_evidence", "requires_approval": True,
                     "input_data": {"value": 1}},
                ]},
            })
            assert response.status_code == 202
            workflow_id = response.json()["workflow_id"]
            for _ in range(100):
                state = client.get(f"/api/v1/workflows/{workflow_id}", headers=headers).json()
                if state["status"] == "waiting_for_approval":
                    break
            assert state["status"] == "waiting_for_approval"
            assert invoked == []

            with client.websocket_connect(f"/api/v1/workflows/{workflow_id}/ws?token={token}") as websocket:
                snapshot = websocket.receive_json()
                assert snapshot["type"] == "snapshot"
                assert snapshot["state"]["status"] == "waiting_for_approval"

            approval = client.post(
                f"/api/v1/workflows/{workflow_id}/tasks/review/approval", headers=headers,
                json={"approved": True, "comment": "Reviewed"},
            )
            assert approval.status_code == 200
            for _ in range(100):
                state = client.get(f"/api/v1/workflows/{workflow_id}", headers=headers).json()
                if state["status"] == "completed":
                    break
            assert state["status"] == "completed"
            assert state["tasks"][0]["output"] == {"result": "finished"}
            trace = client.get(f"/api/v1/workflows/{workflow_id}/trace", headers=headers)
            assert trace.status_code == 200
            assert any(item["message"].startswith("Task state changed to") for item in trace.json()["logs"])
            assert trace.json()["tools"] == []
            assert client.post(f"/api/v1/workflows/{workflow_id}/cancel", headers=headers).status_code == 409
            history = client.get("/api/v1/projects/api-project/workflows", headers=headers)
            assert history.status_code == 200
            assert len(history.json()["workflows"]) == 1
            assert invoked == [{"value": 1}]
    finally:
        asyncio.run(db_engine.dispose())
