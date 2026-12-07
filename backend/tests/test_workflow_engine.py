import asyncio
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agents.workflow.engine import WorkflowEngine
from app.agents.workflow.models import TaskNode, WorkflowDefinition
from app.agents.workflow.websocket import WorkflowConnectionManager
from app.database import Base
import app.database as database_module
from app.models import AgentLog, AgentTask, Project, ToolExecution, User, ValidationResult, WorkflowExecution


def test_definition_rejects_unknown_dependencies_and_cycles():
    with pytest.raises(ValueError, match="unknown tasks"):
        WorkflowDefinition(name="bad", nodes=[TaskNode(task_id="a", agent_type="reserve_evidence",
                                                         depends_on=["missing"])])
    with pytest.raises(ValueError, match="acyclic"):
        WorkflowDefinition(name="cycle", nodes=[
            TaskNode(task_id="a", agent_type="reserve_evidence", depends_on=["b"]),
            TaskNode(task_id="b", agent_type="production_planning", depends_on=["a"]),
        ])


def test_development_database_bootstrap_adds_retry_column_to_existing_schema(tmp_path, monkeypatch):
    database_path = tmp_path / "legacy.db"
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE agent_tasks (id VARCHAR(36) PRIMARY KEY)")

    async def scenario():
        db_engine = create_async_engine(f"sqlite+aiosqlite:///{database_path}")
        monkeypatch.setattr(database_module, "engine", db_engine)
        await database_module.init_db()
        async with db_engine.connect() as connection:
            columns = await connection.run_sync(
                lambda sync_connection: {item["name"] for item in inspect(sync_connection).get_columns("agent_tasks")}
            )
        assert "attempt_count" in columns
        await db_engine.dispose()

    asyncio.run(scenario())


def test_websocket_reconnect_receives_snapshot_and_live_task_events():
    from starlette.websockets import WebSocketDisconnect

    class FakeWebSocket:
        def __init__(self):
            self.messages = []
            self.accepted = False
            self.disconnect = asyncio.Event()

        async def accept(self):
            self.accepted = True

        async def send_json(self, value):
            self.messages.append(value)

        async def receive_text(self):
            await self.disconnect.wait()
            raise WebSocketDisconnect()

    async def scenario():
        manager = WorkflowConnectionManager()
        websocket = FakeWebSocket()
        stream = asyncio.create_task(manager.stream(websocket, "wf-1", lambda: _snapshot()))
        for _ in range(50):
            if websocket.messages:
                break
            await asyncio.sleep(0.005)
        assert websocket.accepted
        assert websocket.messages[0] == {"type": "snapshot", "state": {"status": "running"}}
        await manager.publish("wf-1", {"type": "task", "status": "completed"})
        for _ in range(50):
            if len(websocket.messages) > 1:
                break
            await asyncio.sleep(0.005)
        assert websocket.messages[1]["type"] == "task"
        websocket.disconnect.set()
        with pytest.raises(WebSocketDisconnect):
            await stream

    async def _snapshot():
        return {"status": "running"}

    asyncio.run(scenario())


async def _database(tmp_path: Path):
    db_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'workflow.db'}")
    async with db_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        user = User(id="user-1", email="workflow@example.com", name="Workflow", password_hash="x")
        project = Project(id="project-1", name="Workflow test", owner_id=user.id)
        session.add_all([user, project])
        await session.commit()
    return db_engine, factory


def test_workflow_persists_dag_state_logs_and_runs_independent_nodes_concurrently(tmp_path):
    async def scenario():
        db_engine, factory = await _database(tmp_path)
        active = 0
        maximum_active = 0
        gate = asyncio.Event()
        started = 0

        async def independent(payload, _dependencies):
            nonlocal active, maximum_active, started
            started += 1
            if started == 2:
                gate.set()
            await asyncio.wait_for(gate.wait(), timeout=1)
            active += 1
            maximum_active = max(maximum_active, active)
            await asyncio.sleep(0.03)
            active -= 1
            return {"value": payload["value"]}

        async def consume(payload, dependencies):
            source = payload["source"]
            return {"sum": source + dependencies["left"]["value"]}

        events = []

        async def publish(_workflow_id, event):
            events.append(event)

        engine = WorkflowEngine(factory, {"reserve_evidence": independent,
                                          "geospatial_analyst": independent,
                                          "production_planning": consume}, publish)
        definition = WorkflowDefinition(name="parallel-and-dependent", nodes=[
            TaskNode(task_id="left", agent_type="reserve_evidence", input_data={"value": 3}),
            TaskNode(task_id="right", agent_type="geospatial_analyst", input_data={"value": 4}),
            TaskNode(task_id="final", agent_type="production_planning", depends_on=["left", "right"],
                     input_data={"source": {"$ref": "right.value"}}),
        ])
        created = await engine.create("project-1", "user-1", definition)
        await engine.run(created.workflow_id)
        state = await engine.get_state(created.workflow_id)
        assert state.status == "completed"
        assert maximum_active == 2
        assert {task.task_id for task in state.tasks if task.status == "completed"} == {"left", "right", "final"}
        assert next(task for task in state.tasks if task.task_id == "final").output == {"sum": 7}
        assert events and events[-1]["state"]["status"] == "completed"
        async with factory() as session:
            rows = (await session.execute(select(AgentTask).where(AgentTask.workflow_id == created.workflow_id))).scalars().all()
            logs = (await session.execute(select(AgentLog))).scalars().all()
            assert len(rows) == 3
            assert len(logs) >= 8
        # A fresh engine can read the same persisted state (reconnect/history behavior).
        reconnected = await WorkflowEngine(factory).get_state(created.workflow_id)
        assert reconnected.model_dump(mode="json") == state.model_dump(mode="json")
        await db_engine.dispose()

    asyncio.run(scenario())


def test_workflow_retries_failed_attempt_and_persists_attempt_count(tmp_path):
    async def scenario():
        db_engine, factory = await _database(tmp_path)
        calls = 0

        async def flaky(_payload, _dependencies):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("temporary failure")
            return {"ok": True}

        engine = WorkflowEngine(factory, {"reserve_evidence": flaky})
        created = await engine.create("project-1", "user-1", WorkflowDefinition(name="retry", nodes=[
            TaskNode(task_id="retry-me", agent_type="reserve_evidence", max_retries=1),
        ]))
        await engine.run(created.workflow_id)
        task = (await engine.get_state(created.workflow_id)).tasks[0]
        assert task.status == "completed"
        assert task.attempt_count == 2
        assert calls == 2
        async with factory() as session:
            row = (await session.execute(select(AgentTask))).scalars().one()
            assert row.attempt_count == 2
            assert (await session.execute(select(AgentLog).where(AgentLog.level == "warning"))).scalars().all()
        await db_engine.dispose()

    asyncio.run(scenario())


def test_genuine_agent_workflow_persists_tool_trace_and_validation_checkpoint(tmp_path):
    async def scenario():
        db_engine, factory = await _database(tmp_path)
        engine = WorkflowEngine(factory)
        created = await engine.create("project-1", "user-1", WorkflowDefinition(name="reserve-analysis", nodes=[
            TaskNode(task_id="assays", agent_type="reserve_evidence", input_data={
                "request": "Summarize supplied assays", "assay_grades_mn_percent": [24, 30, 36],
            }),
        ]))
        await engine.run(created.workflow_id)
        async with factory() as session:
            tool_rows = (await session.execute(select(ToolExecution))).scalars().all()
            checks = (await session.execute(select(ValidationResult))).scalars().all()
        assert len(tool_rows) == 1
        assert tool_rows[0].tool_name == "reserve.grade_statistics"
        assert checks[0].overall_status == "passed"
        assert checks[0].passed >= 1
        await db_engine.dispose()

    asyncio.run(scenario())


def test_approval_checkpoint_pauses_then_resumes_and_cancellation_persists(tmp_path):
    async def scenario():
        db_engine, factory = await _database(tmp_path)
        executed = asyncio.Event()

        async def approved_runner(_payload, _dependencies):
            executed.set()
            return {"approved_run": True}

        engine = WorkflowEngine(factory, {"reserve_evidence": approved_runner})
        created = await engine.create("project-1", "user-1", WorkflowDefinition(name="approval", nodes=[
            TaskNode(task_id="checkpoint", agent_type="reserve_evidence", requires_approval=True),
        ]))
        await engine.run(created.workflow_id)
        paused = await engine.get_state(created.workflow_id)
        assert paused.status == "waiting_for_approval"
        assert paused.tasks[0].status == "waiting_for_approval"
        approved = await engine.approve(created.workflow_id, "checkpoint", True, "Reviewed")
        assert approved.tasks[0].status == "ready"
        assert await asyncio.wait_for(executed.wait(), timeout=1)
        for _ in range(100):
            final = await engine.get_state(created.workflow_id)
            if final.status == "completed":
                break
            await asyncio.sleep(0.01)
        assert final.status == "completed"

        started = asyncio.Event()

        async def long_task(_payload, _dependencies):
            started.set()
            await asyncio.Event().wait()

        cancellable = WorkflowEngine(factory, {"production_planning": long_task})
        pending = await cancellable.create("project-1", "user-1", WorkflowDefinition(name="cancel", nodes=[
            TaskNode(task_id="long", agent_type="production_planning"),
        ]))
        cancellable.launch(pending.workflow_id)
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
        except TimeoutError:
            active_task = cancellable._active.get(pending.workflow_id)
            state = await cancellable.get_state(pending.workflow_id)
            assert active_task is not None and not active_task.done(), (
                active_task.exception() if active_task and active_task.done() else state.model_dump()
            )
            raise
        cancelled = await cancellable.cancel(pending.workflow_id)
        assert cancelled.status == "cancelled"
        assert cancelled.tasks[0].status == "cancelled"
        async with factory() as session:
            result_rows = (await session.execute(select(ValidationResult))).scalars().all()
            tool_rows = (await session.execute(select(ToolExecution))).scalars().all()
            assert result_rows == [] and tool_rows == []
        await db_engine.dispose()

    asyncio.run(scenario())


def test_workflow_timeout_and_failure_cancel_dependent_tasks(tmp_path):
    async def scenario():
        db_engine, factory = await _database(tmp_path)

        async def hangs(_payload, _dependencies):
            await asyncio.Event().wait()

        engine = WorkflowEngine(factory, {"reserve_evidence": hangs})
        created = await engine.create("project-1", "user-1", WorkflowDefinition(name="timeout", nodes=[
            TaskNode(task_id="slow", agent_type="reserve_evidence", timeout_seconds=0.02),
            TaskNode(task_id="dependent", agent_type="production_planning", depends_on=["slow"]),
        ]))
        await engine.run(created.workflow_id)
        state = await engine.get_state(created.workflow_id)
        assert state.status == "partial"
        assert next(task for task in state.tasks if task.task_id == "slow").status == "failed"
        assert next(task for task in state.tasks if task.task_id == "dependent").status == "cancelled"
        await db_engine.dispose()

    asyncio.run(scenario())


def test_startup_recovers_persisted_running_workflow(tmp_path):
    async def scenario():
        db_engine, factory = await _database(tmp_path)
        created = await WorkflowEngine(factory, {"reserve_evidence": _unused_runner}).create(
            "project-1", "user-1", WorkflowDefinition(name="recover", nodes=[
                TaskNode(task_id="recover-me", agent_type="reserve_evidence", max_retries=2),
            ])
        )
        async with factory() as session:
            workflow = await session.get(WorkflowExecution, created.workflow_id)
            task = (await session.execute(select(AgentTask))).scalars().one()
            workflow.status = "running"
            task.status = "running"
            task.attempt_count = 1
            await session.commit()

        recovered_runs = 0

        async def runner(_payload, _dependencies):
            nonlocal recovered_runs
            recovered_runs += 1
            return {"recovered": True}

        restarted = WorkflowEngine(factory, {"reserve_evidence": runner})
        await restarted.resume_incomplete()
        for _ in range(100):
            state = await restarted.get_state(created.workflow_id)
            if state.status == "completed":
                break
            await asyncio.sleep(0.02)
        assert state.status == "completed"
        assert state.tasks[0].attempt_count == 2
        assert recovered_runs == 1
        await db_engine.dispose()

    async def _unused_runner(_payload, _dependencies):
        return {"unreachable": True}

    asyncio.run(scenario())
