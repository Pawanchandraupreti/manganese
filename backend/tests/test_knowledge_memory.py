import asyncio
import json
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agents import base as base_agent_module
from app.agents.geospatial_agent import GeospatialAgent
from app.agents.geospatial_agent import GeospatialAgentInput
from app.agents.workflow.engine import WorkflowEngine
from app.agents.workflow.models import TaskNode, WorkflowDefinition
from app.auth.dependencies import get_current_user
from app.database import Base, get_db
from app.knowledge import router as knowledge_module
from app.knowledge.parsers import DocumentParseError, extract_document
from app.knowledge.router import KnowledgeProcessingManager, router as knowledge_router
from app.memory.router import router as memory_router
from app.models import DocumentChunk, KnowledgeDocument, Project, ProjectMemory, User


def test_memory_category_migration_upgrades_and_downgrades_sqlite(tmp_path, monkeypatch):
    from app.config import settings
    url = f"sqlite+aiosqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    command.upgrade(config, "head")
    sync_engine = create_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    try:
        columns = {item["name"]: item["type"] for item in inspect(sync_engine).get_columns("project_memories")}
        assert columns["memory_type"].length == 32
        command.downgrade(config, "7c9f4a2b1d10")
        command.upgrade(config, "head")
        columns = {item["name"]: item["type"] for item in inspect(sync_engine).get_columns("project_memories")}
        assert columns["memory_type"].length == 32
    finally:
        sync_engine.dispose()


def test_supported_document_extractors_keep_page_provenance_and_bound_chunks(tmp_path):
    pdf_path = tmp_path / "report.pdf"
    pdf = canvas.Canvas(str(pdf_path))
    pdf.drawString(40, 760, "Manganese target zone has a reported grade of 31 percent.")
    pdf.showPage()
    pdf.drawString(40, 760, "The sample interval is 4 metres.")
    pdf.save()
    pdf_chunks, pdf_meta = extract_document(pdf_path, ".pdf")
    assert pdf_meta["page_count"] == 2
    assert pdf_chunks[0]["page_number"] == 1
    assert "31 percent" in pdf_chunks[0]["content"]
    assert pdf_chunks[-1]["page_number"] == 2

    docx_path = tmp_path / "field.docx"
    document = Document()
    document.add_paragraph("The eastern lens contains pyrolusite and braunite.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Hole"
    table.cell(0, 1).text = "DH-10"
    document.save(docx_path)
    docx_chunks, docx_meta = extract_document(docx_path, ".docx")
    assert docx_meta["page_count"] is None
    assert "pyrolusite" in docx_chunks[0]["content"] and "DH-10" in docx_chunks[0]["content"]

    csv_path = tmp_path / "evidence.csv"
    csv_path.write_text("formation,observation\nBIF,oxide facies\n", encoding="utf-8")
    csv_chunks, _ = extract_document(csv_path, ".csv")
    assert "formation: BIF" in csv_chunks[0]["content"]

    md_path = tmp_path / "notes.md"
    md_path.write_text("# Field note\n\n" + ("Manganese alteration evidence " * 200), encoding="utf-8")
    md_chunks, _ = extract_document(md_path, ".md")
    assert len(md_chunks) > 1
    assert all(0 < len(chunk["content"]) <= 1800 for chunk in md_chunks)

    bad_path = tmp_path / "broken.docx"
    bad_path.write_bytes(b"not a zip package")
    try:
        extract_document(bad_path, ".docx")
    except DocumentParseError:
        pass
    else:
        raise AssertionError("Malformed DOCX should fail validation")


def test_knowledge_and_project_memory_apis_are_persisted_isolated_and_agent_retrievable(tmp_path, monkeypatch):
    async def prepare():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'knowledge.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        owner = User(id="knowledge-owner", email="knowledge@example.com", name="Owner", password_hash="x")
        other = User(id="knowledge-other", email="other@example.com", name="Other", password_hash="x")
        async with factory() as db:
            db.add_all([owner, other,
                        Project(id="knowledge-project", name="Knowledge", owner_id=owner.id),
                        Project(id="other-project", name="Other", owner_id=other.id)])
            await db.commit()
        return engine, factory, owner, other

    engine, factory, owner, other = asyncio.run(prepare())
    monkeypatch.setattr(knowledge_module, "async_session", factory)
    monkeypatch.setattr(base_agent_module, "async_session", factory)
    from app.config import settings
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    app = FastAPI()
    app.include_router(knowledge_router)
    app.include_router(memory_router)

    async def override_db():
        async with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    current_user = {"value": owner}
    app.dependency_overrides[get_current_user] = lambda: current_user["value"]
    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/projects/knowledge-project/memories", json={
                "memory_type": "assumption", "key": "target manganese grade",
                "value": "The planning target is 31 percent Mn; this is a user assumption.",
                "source": "planning meeting notes", "agent_type": "reserve_evidence",
            })
            assert created.status_code == 201
            memory_id = created.json()["id"]
            assert created.json()["source"] == "planning meeting notes"
            default_source = client.post("/api/v1/projects/knowledge-project/memories", json={
                "memory_type": "risk", "key": "weather risk", "value": "Access may be delayed by rainfall.",
            })
            assert default_source.status_code == 201
            default_source_id = default_source.json()["id"]
            assert default_source.json()["source"] == f"user:{owner.id}"
            relevant = client.get("/api/v1/projects/knowledge-project/memories/relevant",
                                 params={"query": "manganese target grade"})
            assert relevant.status_code == 200 and relevant.json()[0]["id"] == memory_id

            async def read_memory():
                async with factory() as db:
                    return await db.get(ProjectMemory, memory_id)
            assert asyncio.run(read_memory()).value.startswith("The planning target")
            agent = GeospatialAgent()
            execution = asyncio.run(agent.run(GeospatialAgentInput(request="Check manganese grade target"),
                                              project_id="knowledge-project"))
            assert execution.status == "completed"
            assert execution.memory_context[0]["id"] == memory_id

            async def run_agent_workflow():
                workflow_engine = WorkflowEngine(factory)
                created = await workflow_engine.create("knowledge-project", owner.id, WorkflowDefinition(
                    name="memory-aware-grade-review", nodes=[TaskNode(
                        task_id="review", agent_type="reserve_evidence",
                        input_data={"request": "Review manganese target grade", "assay_grades_mn_percent": [28, 31]},
                    )],
                ))
                await workflow_engine.run(created.workflow_id)
                return await workflow_engine.get_state(created.workflow_id)

            workflow = asyncio.run(run_agent_workflow())
            assert workflow.status == "completed"
            assert workflow.tasks[0].output["project_memory_context"][0]["id"] == memory_id

            upload = client.post("/api/v1/projects/knowledge-project/knowledge/documents", files={
                "file": ("field-notes.txt", b"Pyrolusite is present in the eastern lens.\n"
                                              b"The field team mapped two manganese horizons.", "text/plain")
            })
            assert upload.status_code == 202
            document_id = upload.json()["id"]
            assert upload.json()["status"] == "processing"
            state = _wait_for_document(client, document_id, {"indexed"})
            assert state["chunk_count"] == 1
            assert state["metadata"]["original_filename"] == "field-notes.txt"
            result = client.post("/api/v1/projects/knowledge-project/knowledge/search", json={
                "query": "eastern lens pyrolusite", "limit": 5,
            })
            assert result.status_code == 200
            citation = result.json()["citations"][0]
            assert citation["document_name"] == "field-notes"
            assert citation["page_number"] is None
            assert citation["chunk_id"] and "pyrolusite" in citation["passage"].casefold()
            assert citation["source_metadata"]["original_filename"] == "field-notes.txt"
            original = client.get(f"/api/v1/knowledge/documents/{document_id}/original")
            assert original.status_code == 200 and b"Pyrolusite" in original.content

            rejected = client.post("/api/v1/projects/knowledge-project/knowledge/documents", files={
                "file": ("broken.txt", b"\xff malformed UTF-8", "text/plain")
            })
            assert rejected.status_code == 202
            error_document_id = rejected.json()["id"]
            error_state = _wait_for_document(client, error_document_id, {"error"})
            assert "UTF-8" in error_state["metadata"]["processing_error"]
            failed_original = client.get(f"/api/v1/knowledge/documents/{error_document_id}/original")
            assert failed_original.status_code == 200 and failed_original.content == b"\xff malformed UTF-8"

            current_user["value"] = other
            denied = client.get(f"/api/v1/knowledge/documents/{document_id}")
            assert denied.status_code == 403
            other_search = client.post("/api/v1/projects/other-project/knowledge/search", json={
                "query": "pyrolusite eastern lens",
            })
            assert other_search.status_code == 200 and other_search.json()["citations"] == []
            current_user["value"] = owner

            updated = client.patch(f"/api/v1/memories/{memory_id}", json={
                "memory_type": "geological_observation", "value": "Oxide facies observed in two intervals.",
            })
            assert updated.status_code == 200 and updated.json()["memory_type"] == "geological_observation"
            assert client.get("/api/v1/projects/knowledge-project/memories",
                              params={"memory_type": "geological_observation"}).json()[0]["id"] == memory_id
            assert client.delete(f"/api/v1/memories/{memory_id}").status_code == 204
            assert client.delete(f"/api/v1/memories/{default_source_id}").status_code == 204
            assert client.delete(f"/api/v1/knowledge/documents/{document_id}").status_code == 204
            assert client.delete(f"/api/v1/knowledge/documents/{error_document_id}").status_code == 204
            assert client.get(f"/api/v1/knowledge/documents/{document_id}").status_code == 404
    finally:
        asyncio.run(engine.dispose())


def test_startup_recovers_a_persisted_document_processing_record(tmp_path, monkeypatch):
    async def scenario():
        upload_root = tmp_path / "recovery-uploads"
        relative_path = "knowledge/project-recovery/document-recovery/original.txt"
        original_path = upload_root / relative_path
        original_path.parent.mkdir(parents=True)
        original_path.write_text("Manganese oxidation is documented in the field log.", encoding="utf-8")
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'knowledge-recovery.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as db:
            owner = User(id="knowledge-recovery-owner", email="recover-knowledge@example.com",
                         name="Recover", password_hash="x")
            project = Project(id="project-recovery", name="Recovery", owner_id=owner.id)
            document = KnowledgeDocument(
                id="document-recovery", project_id=project.id, name="Interrupted log", file_type="txt",
                file_path=relative_path, file_size=original_path.stat().st_size, status="processing",
                extra_metadata=json.dumps({"original_filename": "field-log.txt"}),
            )
            db.add_all([owner, project, document])
            await db.commit()
        monkeypatch.setattr(knowledge_module, "async_session", factory)
        from app.config import settings
        monkeypatch.setattr(settings, "upload_dir", str(upload_root))
        manager = KnowledgeProcessingManager()
        await manager.resume_processing()
        for _ in range(200):
            async with factory() as db:
                stored = await db.get(KnowledgeDocument, "document-recovery")
                state = stored.status
            if state != "processing":
                break
            await asyncio.sleep(0.01)
        await manager.shutdown()
        assert state == "indexed"
        async with factory() as db:
            rows = await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == "document-recovery"))
            assert "oxidation" in rows.scalars().first().content
        await engine.dispose()


def _wait_for_document(client, document_id, statuses):
    for _ in range(300):
        response = client.get(f"/api/v1/knowledge/documents/{document_id}")
        if response.status_code == 200 and response.json()["status"] in statuses:
            return response.json()
        time.sleep(0.01)
    raise AssertionError(f"Document {document_id} did not reach {sorted(statuses)}")
