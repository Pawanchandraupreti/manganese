import asyncio
from datetime import datetime, timezone

import pytest

from app.agents.agent_models import AgentExecution, AgentRunContext, AgentToolCall
from app.agents.geospatial_agent import GeospatialAgent
from app.agents.llm import LLMProvider
from app.agents.orchestrator import OrchestratorAgent
from app.agents.production_agent import ProductionPlanningAgent
from app.agents.reserve_agent import ReserveEvidenceAgent
from app.agents.validation_agent import ValidationRiskAgent
from app.analytical_tools.registry import get_tool
from app.geospatial.tools import Coordinate
from app.production.tools import ScheduleInput
from app.reserves.tools import ResourceInput


def test_geospatial_agent_selects_only_permitted_tools_and_reports_bad_coordinates():
    agent = GeospatialAgent()
    result = asyncio.run(agent.run({
        "request": "Check this boundary and collars",
        "boundary_geojson": {"type": "Polygon", "coordinates": [[[0, 0], [0.01, 0], [0.01, 0.01], [0, 0.01], [0, 0]]]},
        "drill_hole_coordinates": [
            {"longitude": 0.001, "latitude": 0.001},
            {"longitude": 0.002, "latitude": 0.001},
            {"longitude": 200, "latitude": 0},
        ],
        "cluster_radius_m": 200,
    }))
    assert result.status == "completed"
    assert result.agent_id == "geospatial_analyst"
    assert result.output["analyses"]["boundary_area"]["area_m2"] > 0
    assert result.output["analyses"]["coordinate_quality"]["valid_count"] == 2
    assert "spatial_clusters" in result.output["analyses"]
    assert {call.tool_name for call in result.tool_calls} <= set(agent.allowed_tools)
    warning_findings = [f for f in result.output["findings"] if f["evidence_class"] == "warning"]
    assert warning_findings


def test_agent_tool_permissions_are_enforced():
    agent = GeospatialAgent()

    async def attempt():
        return await agent.execute_tool("reserve.resource_estimate", {}, AgentRunContext("test-run"))

    with pytest.raises(PermissionError):
        asyncio.run(attempt())


def test_reserve_agent_uses_assays_explicit_resource_inputs_and_assumptions():
    result = asyncio.run(ReserveEvidenceAgent().run({
        "request": "Summarize grade and calculate the explicit case",
        "assay_grades_mn_percent": [20, 30, None, 40],
        "resource_inputs": {"area_m2": 1000, "thickness_m": 10, "density_t_per_m3": 2.5,
                            "grade_mn_percent": 30, "recovery_percent": 80},
        "sensitivity_variation_percent": 10,
        "user_assumptions": ["Thickness is assumed uniform over the supplied area."],
    }))
    assert result.status == "completed"
    calculations = result.output["calculations"]
    assert calculations["grade_statistics"]["sample_count"] == 3
    assert calculations["resource_estimate"]["estimate"]["ore_tonnes"] == 25_000
    assert "sensitivity" in calculations
    assert result.output["user_assumptions"] == ["Thickness is assumed uniform over the supplied area."]
    assert "do not establish a certified" in result.output["limitations"][0]
    assert all(f["evidence_class"] != "calculated" or f["source_tool"] for f in result.output["findings"])


def test_production_agent_executes_schedule_and_explicit_bottleneck():
    result = asyncio.run(ProductionPlanningAgent().run({
        "request": "Schedule the supplied inventory and identify the limiting capacity",
        "schedule": {"ore_resource_tonnes": 500, "nominal_capacity_t_per_year": 200,
                     "availability_percent": 100, "utilization_percent": 80,
                     "ore_grade_mn_percent": 40, "recovery_percent": 90,
                     "ramp_up_percent_by_year": [50]},
        "bottleneck_capacities_t_per_year": {"mine": 200, "plant": 150, "rail": 180},
    }))
    assert result.status == "completed"
    assert result.output["calculations"]["schedule"]["total_ore_mined_tonnes"] == 500
    assert result.output["calculations"]["bottleneck"]["bottleneck"] == "plant"
    assert {call.tool_name for call in result.tool_calls} == {"production.schedule", "production.bottleneck"}


def test_validation_agent_recomputes_resource_equations_and_flags_tampering():
    payload = {"area_m2": 1000, "thickness_m": 10, "density_t_per_m3": 2.5,
               "grade_mn_percent": 30, "recovery_percent": 80}
    tool = get_tool("reserve.resource_estimate")
    calculated = tool.execute(payload)
    record = AgentToolCall(tool_name=calculated.tool_name, status=calculated.status,
                           input=payload, output=calculated.output, provenance=calculated.provenance,
                           duration_ms=calculated.duration_ms)
    good = asyncio.run(ValidationRiskAgent().run({"tool_calls": [record]}))
    assert good.status == "completed"
    assert good.output["overall_status"] == "passed"

    tampered_output = {**calculated.output, "estimate": {**calculated.output["estimate"], "ore_tonnes": 7}}
    tampered = record.model_copy(update={"output": tampered_output})
    rejected = asyncio.run(ValidationRiskAgent().run({
        "tool_calls": [tampered], "unsupported_claims": ["This deposit is proven economic."]
    }))
    assert rejected.output["overall_status"] == "failed"
    assert rejected.output["checks_failed"] == 1
    assert rejected.output["warnings"] == 1
    assert rejected.output["unsupported_claims"] == ["This deposit is proven economic."]


def test_orchestrator_runs_meaningful_reserve_to_production_workflow_and_validates():
    orchestration = OrchestratorAgent()
    result = asyncio.run(orchestration.run({
        "objective": "Assess the supplied area and schedule production from the resulting ore estimate",
        "geospatial": {
            "request": "Measure boundary and inspect collars",
            "boundary_geojson": {"type": "Polygon", "coordinates": [[[0, 0], [0.01, 0], [0.01, 0.01], [0, 0.01], [0, 0]]]},
            "drill_hole_coordinates": [{"longitude": 0.001, "latitude": 0.001},
                                       {"longitude": 0.002, "latitude": 0.001}],
        },
        "reserve": {
            "request": "Calculate potential inventory from supplied assumptions",
            "resource_inputs": {"area_m2": 1000, "thickness_m": 10, "density_t_per_m3": 2.5,
                                "grade_mn_percent": 30, "recovery_percent": 80},
        },
        "production": {
            "request": "Schedule inventory from the reserve task",
            "schedule": {"ore_resource_tonnes": 999999, "nominal_capacity_t_per_year": 10000,
                         "availability_percent": 100, "utilization_percent": 100,
                         "ore_grade_mn_percent": 30, "recovery_percent": 80},
        },
        "use_reserve_estimate_for_production": True,
    }))
    assert result.status == "completed"
    assert result.output["overall_status"] == "completed"
    tasks = result.output["agent_executions"]
    assert set(tasks) == {"geospatial_analyst", "reserve_evidence", "production_planning"}
    production_task = tasks["production_planning"]
    assert production_task["output"]["calculations"]["schedule"]["total_ore_mined_tonnes"] == 25_000
    assert production_task["tool_calls"][0]["input"]["ore_resource_tonnes"] == 25_000
    plan = {task["agent_id"]: task["depends_on"] for task in result.output["plan"]}
    assert plan["production_planning"] == ["reserve_evidence"]
    assert result.output["validation_execution"]["output"]["overall_status"] == "passed"


def test_orchestrator_runs_independent_agents_concurrently():
    orchestrator = OrchestratorAgent()
    both_started = asyncio.Event()
    started_count = 0

    async def ready_execution(agent_id: str, role: str):
        nonlocal started_count
        started_count += 1
        if started_count == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=0.5)
        now = datetime.now(timezone.utc)
        return AgentExecution(execution_id=agent_id, agent_id=agent_id, role=role, status="completed",
                              started_at=now, completed_at=now, duration_ms=0,
                              output={"summary": f"{agent_id} completed",
                                      "findings": ([{"evidence_class": "warning",
                                                     "statement": "Spatial inputs are incomplete."}]
                                                   if agent_id == "geospatial_analyst" else [])})

    async def fake_geospatial(_value):
        return await ready_execution("geospatial_analyst", "Geospatial analyst")

    async def fake_reserve(_value):
        return await ready_execution("reserve_evidence", "Reserve evidence analyst")

    orchestrator.geospatial_agent.run = fake_geospatial
    orchestrator.reserve_agent.run = fake_reserve
    result = asyncio.run(orchestrator.run({
        "objective": "Run independent structured checks",
        "geospatial": {"request": "spatial"},
        "reserve": {"request": "grade"},
    }))
    assert result.status == "completed"
    assert started_count == 2
    assert "Spatial inputs are incomplete." in result.output["warnings"]


def test_demo_llm_does_not_return_fabricated_domain_measurements():
    provider = LLMProvider(provider="demo")
    text = asyncio.run(provider.generate("Estimate manganese reserve"))
    structured = asyncio.run(provider.generate_structured("Estimate manganese reserve"))
    assert "does not produce geological or production findings" in text
    assert structured["mode"] == "demo"
    assert "11500000" not in str(structured)


def test_real_llm_interpretation_is_labeled_and_tool_citations_are_filtered():
    class StubProvider:
        provider = "openai"

        async def generate_structured(self, **_kwargs):
            return {"summary": "The supplied collars form a compact pattern.",
                    "recommendations": ["Review collar coverage."], "limitations": [],
                    "cited_tool_names": ["geospatial.drill_hole_distribution", "unregistered.tool"]}

    result = asyncio.run(GeospatialAgent(StubProvider()).run({
        "request": "Describe collar spacing",
        "drill_hole_coordinates": [{"longitude": 0, "latitude": 0},
                                   {"longitude": 0.001, "latitude": 0}],
    }))
    interpretation = result.output["interpretation"]
    assert interpretation["evidence_class"] == "interpretation"
    assert interpretation["cited_tool_names"] == ["geospatial.drill_hole_distribution"]
