import asyncio
import json
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.dependencies import get_current_user
from app.database import Base, get_db
from app.datasets import router as dataset_router_module
from app.datasets.router import DatasetProcessingManager, router as datasets_router
from app.geospatial.router import router as geospatial_router
from app.models import Dataset, Project, ProjectMember, User
from app.projects.router import router as projects_router
from app.reserves.router import router as evidence_router


def test_project_dataset_geospatial_drillhole_and_sample_apis_round_trip(tmp_path, monkeypatch):
    async def prepare():
        db_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'domains.db'}")
        async with db_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            user = User(id="domain-user", email="domains@example.com", name="Domain", password_hash="x")
            session.add(user)
            await session.commit()
        return db_engine, factory, user

    db_engine, factory, user = asyncio.run(prepare())
    monkeypatch.setattr(dataset_router_module, "async_session", factory)
    from app.config import settings
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))

    app = FastAPI()
    for router in (projects_router, datasets_router, geospatial_router, evidence_router):
        app.include_router(router)

    async def override_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    current_user = {"value": user}
    app.dependency_overrides[get_current_user] = lambda: current_user["value"]

    boundary = {"type": "Polygon", "coordinates": [[[77, 28], [77.01, 28], [77.01, 28.01],
                                                        [77, 28.01], [77, 28]]]}
    try:
        with TestClient(app) as client:
            project_response = client.post("/api/v1/projects", json={
                "name": "  Field Project  ", "description": "API test", "config": {"unit_system": "metric"},
            })
            assert project_response.status_code == 201
            project = project_response.json()
            project_id = project["id"]
            assert project["name"] == "Field Project"
            assert project["membership_role"] == "owner"
            assert client.get("/api/v1/projects").json()[0]["id"] == project_id

            area_response = client.post(f"/api/v1/projects/{project_id}/mining-areas", json={
                "name": "Lease boundary", "boundary_geojson": boundary, "metadata": {"source": "survey"},
            })
            assert area_response.status_code == 201
            area = area_response.json()
            assert area["area_sq_km"] > 0
            assert client.get(f"/api/v1/mining-areas/{area['id']}").status_code == 200

            layer_response = client.post(f"/api/v1/projects/{project_id}/spatial-layers", json={
                "name": "Boundary", "layer_type": "boundary", "geojson": boundary,
                "style": {"stroke": "#ff0000"},
            })
            assert layer_response.status_code == 201
            layer_id = layer_response.json()["id"]
            viewer = User(id="domain-viewer", email="viewer@example.com", name="Viewer", password_hash="x")
            async def add_viewer():
                async with factory() as session:
                    session.add(viewer)
                    session.add(ProjectMember(project_id=project_id, user_id=viewer.id, role="viewer"))
                    await session.commit()
            asyncio.run(add_viewer())
            current_user["value"] = viewer
            assert client.get(f"/api/v1/projects/{project_id}/spatial-layers").status_code == 200
            assert client.patch(f"/api/v1/spatial-layers/{layer_id}", json={"visible": False}).status_code == 403
            current_user["value"] = User(id="domain-outsider", email="outside@example.com", name="Outside", password_hash="x")
            assert client.get(f"/api/v1/projects/{project_id}").status_code == 403
            current_user["value"] = viewer
            current_user["value"] = user
            assert client.patch(f"/api/v1/spatial-layers/{layer_id}", json={"visible": False}).json()["visible"] is False
            assert client.get(f"/api/v1/projects/{project_id}/spatial-layers").json()[0]["id"] == layer_id

            hole_response = client.post(f"/api/v1/projects/{project_id}/drill-holes", json={
                "name": "DH-001", "collar_longitude": 77.005, "collar_latitude": 28.005,
                "total_depth_m": 100,
            })
            assert hole_response.status_code == 201
            hole_id = hole_response.json()["id"]
            sample_response = client.post(f"/api/v1/drill-holes/{hole_id}/samples", json={
                "depth_from_m": 10, "depth_to_m": 12, "grade_mn_percent": 32.5,
                "grade_fe_percent": 8, "sample_type": "core", "metadata": {"lab": "A"},
            })
            assert sample_response.status_code == 201
            sample_id = sample_response.json()["id"]
            assert client.post(f"/api/v1/drill-holes/{hole_id}/samples", json={
                "depth_from_m": 99, "depth_to_m": 101, "grade_mn_percent": 20,
            }).status_code == 422
            assert client.get(f"/api/v1/drill-holes/{hole_id}").json()["sample_count"] == 1
            assert client.patch(f"/api/v1/samples/{sample_id}", json={"grade_mn_percent": 33}).json()["grade_mn_percent"] == 33
            assert len(client.get(f"/api/v1/drill-holes/{hole_id}/samples").json()) == 1

            analysis = client.post(f"/api/v1/projects/{project_id}/geospatial/analyze", json={
                "request": "Measure boundary and collar spacing", "boundary_geojson": boundary,
                "drill_hole_coordinates": [{"longitude": 77.005, "latitude": 28.005},
                                            {"longitude": 77.006, "latitude": 28.005}],
            })
            assert analysis.status_code == 200
            assert "boundary_area" in analysis.json()["output"]["analyses"]

            geojson_bytes = json.dumps({"type": "FeatureCollection", "features": [
                {"type": "Feature", "properties": {"hole": "DH-001"},
                 "geometry": {"type": "Point", "coordinates": [77.005, 28.005]}}
            ]}).encode()
            upload = client.post(f"/api/v1/projects/{project_id}/datasets", files={
                "file": ("..\\collars.geojson", geojson_bytes, "application/geo+json")
            })
            assert upload.status_code == 202
            dataset = upload.json()
            dataset_id = dataset["id"]
            assert dataset["file_name"] == "collars.geojson"
            state = _wait_for_dataset(client, dataset_id, {"ready"})
            assert state["status"] == "ready"
            normalized = client.get(f"/api/v1/datasets/{dataset_id}/data").json()
            assert normalized["geojson"]["features"][0]["properties"]["hole"] == "DH-001"
            original = client.get(f"/api/v1/datasets/{dataset_id}/original")
            assert original.status_code == 200 and original.content == geojson_bytes
            assert client.get(f"/api/v1/projects/{project_id}/datasets").json()[0]["id"] == dataset_id

            from app.config import settings
            monkeypatch.setattr(settings, "max_upload_size_mb", 1)
            oversized = client.post(f"/api/v1/projects/{project_id}/datasets", files={
                "file": ("large.csv", b"x" * (1024 * 1024 + 1), "text/csv")
            })
            assert oversized.status_code == 413

            invalid_upload = client.post(f"/api/v1/projects/{project_id}/datasets", files={
                "file": ("invalid.csv", b"id,id\n1,2\n", "text/csv")
            })
            assert invalid_upload.status_code == 202
            invalid_dataset_id = invalid_upload.json()["id"]
            failed_dataset = _wait_for_dataset(client, invalid_dataset_id, {"error"})
            assert failed_dataset["status"] == "error"
            assert "unique" in failed_dataset["metadata"]["processing_error"]
            assert client.get(f"/api/v1/datasets/{invalid_dataset_id}/original").content == b"id,id\n1,2\n"

            summary = client.get(f"/api/v1/projects/{project_id}/summary").json()
            assert summary["drill_holes"] == 1 and summary["geological_samples"] == 1
            assert client.delete(f"/api/v1/projects/{project_id}").status_code == 409
            assert client.delete(f"/api/v1/spatial-layers/{layer_id}").status_code == 204
            assert client.delete(f"/api/v1/mining-areas/{area['id']}").status_code == 204
            assert client.delete(f"/api/v1/datasets/{dataset_id}").status_code == 204
            assert client.delete(f"/api/v1/datasets/{invalid_dataset_id}").status_code == 204
            assert client.delete(f"/api/v1/samples/{sample_id}").status_code == 204
            assert client.delete(f"/api/v1/drill-holes/{hole_id}").status_code == 204
            async def remove_membership():
                async with factory() as session:
                    await session.execute(delete(ProjectMember).where(ProjectMember.project_id == project_id))
                    await session.commit()
            asyncio.run(remove_membership())
            assert client.delete(f"/api/v1/projects/{project_id}").status_code == 204
    finally:
        asyncio.run(db_engine.dispose())


def _wait_for_dataset(client, dataset_id: str, terminal_statuses: set[str]) -> dict:
    for _ in range(200):
        response = client.get(f"/api/v1/datasets/{dataset_id}")
        if response.status_code == 200 and response.json()["status"] in terminal_statuses:
            return response.json()
        time.sleep(0.01)
    raise AssertionError(f"Dataset {dataset_id} did not reach {sorted(terminal_statuses)}")


def test_startup_resumes_a_persisted_dataset_processing_record(tmp_path, monkeypatch):
    async def scenario():
        upload_root = tmp_path / "resumed-uploads"
        relative_original = "project-recovery/dataset-recovery/original.geojson"
        original_path = upload_root / relative_original
        original_path.parent.mkdir(parents=True)
        original_path.write_text(json.dumps({"type": "Point", "coordinates": [77, 28]}), encoding="utf-8")
        db_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'recovery.db'}")
        async with db_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            user = User(id="recovery-user", email="recover@example.com", name="Recover", password_hash="x")
            project = Project(id="project-recovery", name="Recovery", owner_id=user.id)
            dataset = Dataset(id="dataset-recovery", project_id=project.id, name="Queued", type="geojson",
                              file_path=relative_original, file_size=original_path.stat().st_size,
                              status="processing", extra_metadata=json.dumps({"original_filename": "point.geojson"}))
            session.add_all([user, project, dataset])
            await session.commit()

        monkeypatch.setattr(dataset_router_module, "async_session", factory)
        from app.config import settings
        monkeypatch.setattr(settings, "upload_dir", str(upload_root))
        manager = DatasetProcessingManager()
        await manager.resume_processing()
        for _ in range(200):
            async with factory() as session:
                stored = await session.get(Dataset, "dataset-recovery")
                state = stored.status
            if state != "processing":
                break
            await asyncio.sleep(0.01)
        await manager.shutdown()
        assert state == "ready"
        async with factory() as session:
            stored = await session.get(Dataset, "dataset-recovery")
            metadata = json.loads(stored.extra_metadata)
        assert (upload_root / metadata["_normalized_path"]).is_file()
        await db_engine.dispose()

    asyncio.run(scenario())
