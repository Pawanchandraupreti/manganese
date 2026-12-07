"""Persisted production planning scenarios and deterministic planning tools."""

import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.analytical_tools.router import router as tools_router
from app.auth.dependencies import get_current_user
from app.database import Base, get_db
from app.models import Project, User
from app.production.router import router as production_router


def test_production_scenarios_schedule_comparison_sensitivity_and_access(tmp_path):
    async def prepare():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'production-stage12.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        owner = User(id="prod-owner", email="prod@example.com", name="Owner", password_hash="x")
        outsider = User(id="prod-outsider", email="outsider-prod@example.com", name="Outsider", password_hash="x")
        async with factory() as session:
            session.add_all([owner, outsider, Project(id="prod-project", name="East Ridge", owner_id=owner.id)])
            await session.commit()
        return engine, factory, owner, outsider

    engine, factory, owner, outsider = asyncio.run(prepare())
    app = FastAPI()
    app.include_router(tools_router)
    app.include_router(production_router)

    async def override_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    current = {"user": owner}
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    base = {"name": "Base", "description": "Initial plan", "ore_resource_tonnes": 1_000_000,
            "nominal_capacity_t_per_year": 100_000, "availability_percent": 90,
            "utilization_percent": 80, "ore_grade_mn_percent": 30, "recovery_percent": 75}
    try:
        with TestClient(app) as client:
            listed = client.get("/api/v1/tools")
            assert listed.status_code == 200
            assert {"production.throughput", "production.schedule", "production.sensitivity"}.issubset(
                {tool["name"] for tool in listed.json()})

            created = client.post("/api/v1/projects/prod-project/production/scenarios", json=base)
            assert created.status_code == 201, created.text
            scenario_id = created.json()["id"]
            assert created.json()["status"] == "draft"
            calculated = client.post(f"/api/v1/production/scenarios/{scenario_id}/calculate")
            assert calculated.status_code == 200, calculated.text
            result = calculated.json()["results"]["result"]
            assert result["effective_capacity_t_per_year"] == 72_000
            assert result["mine_life_years"] == 1_000_000 / 72_000
            assert result["annual_recovered_mn_tonnes_at_steady_state"] == 16_200
            assert calculated.json()["status"] == "calculated"
            assert len(client.get("/api/v1/projects/prod-project/production/scenarios").json()) == 1

            second = {**base, "name": "Expanded", "ore_resource_tonnes": 2_000_000,
                      "nominal_capacity_t_per_year": 150_000}
            second_id = client.post("/api/v1/projects/prod-project/production/scenarios", json=second).json()["id"]
            compare = client.post("/api/v1/projects/prod-project/production/scenarios/compare",
                                  json={"scenarios": [base, second]})
            assert compare.status_code == 200, compare.text
            assert len(compare.json()["results"]["scenarios"]) == 2
            assert compare.json()["results"]["scenarios"][1]["effective_capacity_t_per_year"] == 108_000

            tool_input = {key: base[key] for key in (
                "ore_resource_tonnes", "nominal_capacity_t_per_year", "availability_percent",
                "utilization_percent", "ore_grade_mn_percent", "recovery_percent")}
            schedule = client.post("/api/v1/tools/production.schedule/execute", json={
                **tool_input, "ramp_up_percent_by_year": [80, 90], "maximum_years": 100,
            })
            assert schedule.status_code == 200, schedule.text
            output = schedule.json()["output"]
            assert output["depleted"] is True
            assert output["schedule"][0]["ore_mined_tonnes"] == 57_600
            assert output["schedule"][-1]["resource_remaining_tonnes"] == 0

            sensitivity = client.post("/api/v1/tools/production.sensitivity/execute", json={
                "ore_resource_tonnes": base["ore_resource_tonnes"],
                "nominal_capacity_t_per_year": base["nominal_capacity_t_per_year"],
                "availability_percent": base["availability_percent"],
                "utilization_percent": base["utilization_percent"], "variation_percent": 10,
            })
            assert sensitivity.status_code == 200, sensitivity.text
            assert sensitivity.json()["output"]["base_mine_life_years"] == result["mine_life_years"]
            assert client.post("/api/v1/tools/production.schedule/execute", json={**tool_input,
                               "ramp_up_percent_by_year": [0]}).status_code == 422

            updated = client.patch(f"/api/v1/production/scenarios/{scenario_id}", json={"ore_grade_mn_percent": 35})
            assert updated.status_code == 200
            assert updated.json()["status"] == "draft" and updated.json()["results"] is None
            current["user"] = outsider
            assert client.get("/api/v1/projects/prod-project/production/scenarios").status_code == 403
            assert client.delete(f"/api/v1/production/scenarios/{scenario_id}").status_code == 403
            current["user"] = owner
            assert client.delete(f"/api/v1/production/scenarios/{second_id}").status_code == 204
    finally:
        asyncio.run(engine.dispose())
