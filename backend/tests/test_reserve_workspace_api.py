"""Authenticated reserve tool and persisted assessment API coverage."""

import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.analytical_tools.router import router as tools_router
from app.auth.dependencies import get_current_user
from app.database import Base, get_db
from app.models import Project, User
from app.reserves.router import assessment_router


def test_reserve_tools_and_saved_assessments_are_deterministic_and_project_scoped(tmp_path):
    async def prepare():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'reserve-workspace.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        owner = User(id="reserve-owner", email="reserve@example.com", name="Owner", password_hash="x")
        outsider = User(id="reserve-outsider", email="outsider@example.com", name="Outsider", password_hash="x")
        async with factory() as session:
            session.add_all([owner, outsider, Project(id="reserve-project", name="East Ridge", owner_id=owner.id)])
            await session.commit()
        return engine, factory, owner, outsider

    engine, factory, owner, outsider = asyncio.run(prepare())
    app = FastAPI()
    app.include_router(tools_router)
    app.include_router(assessment_router)

    async def override_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    current = {"user": owner}
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/tools").status_code == 200
            base = {"area_m2": 10_000, "thickness_m": 5, "density_t_per_m3": 2.7,
                    "grade_mn_percent": 30, "recovery_percent": 75}
            calculated = client.post("/api/v1/tools/reserve.resource_estimate/execute", json=base)
            assert calculated.status_code == 200
            output = calculated.json()
            assert output["status"] == "completed"
            assert output["output"]["estimate"]["volume_m3"] == 50_000
            assert output["output"]["estimate"]["ore_tonnes"] == 135_000
            assert output["output"]["estimate"]["contained_mn_tonnes"] == 40_500
            assert output["output"]["estimate"]["recoverable_mn_tonnes"] == 30_375
            assert output["provenance"]["result_kind"] == "calculated"

            grades = client.post("/api/v1/tools/reserve.grade_statistics/execute",
                                 json={"grades_mn_percent": [30, 40, None]})
            assert grades.status_code == 200
            assert grades.json()["output"]["sample_count"] == 2
            assert grades.json()["output"]["missing_count"] == 1
            assert client.post("/api/v1/tools/reserve.grade_statistics/execute",
                               json={"grades_mn_percent": [101]}).status_code == 422
            assert client.post("/api/v1/tools/production.throughput/execute", json={}).status_code == 422

            scenarios = {}
            for name, factor in (("low", 0.8), ("base", 1.0), ("high", 1.2)):
                scenarios[name] = {**base, "area_m2": base["area_m2"] * factor}
            scenario_response = client.post("/api/v1/tools/reserve.resource_scenarios/execute",
                                            json={"scenarios": scenarios}).json()
            result = {"scenarios": scenarios, "estimates": scenario_response["output"]["estimates"],
                      "classification": scenario_response["output"]["classification"],
                      "provenance": scenario_response["provenance"]}
            saved = client.post("/api/v1/projects/reserve-project/reserve-assessments", json={
                "methodology": "Deterministic volume and grade scenario",
                "evidence_summary": "One saved evidence snapshot",
                "confidence_score": 0,
                "resource_estimate": result,
                "assumptions": ["User-supplied area and thickness", "Not a certified resource or reserve"],
            })
            assert saved.status_code == 201, saved.text
            saved_id = saved.json()["id"]
            assert saved.json()["status"] == "unclassified_scenario"
            assert saved.json()["resource_estimate"]["estimates"]["base"]["ore_tonnes"] == 135_000
            assert len(client.get("/api/v1/projects/reserve-project/reserve-assessments").json()) == 1

            current["user"] = outsider
            assert client.get("/api/v1/projects/reserve-project/reserve-assessments").status_code == 403
            assert client.delete(f"/api/v1/reserve-assessments/{saved_id}").status_code == 403
            current["user"] = owner
            assert client.delete(f"/api/v1/reserve-assessments/{saved_id}").status_code == 204
            assert client.get("/api/v1/projects/reserve-project/reserve-assessments").json() == []
    finally:
        asyncio.run(engine.dispose())
