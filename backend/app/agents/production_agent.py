"""Agent that calculates production schedules and scenario comparisons."""

from typing import Any

from pydantic import Field

from app.agents.agent_models import AgentFinding, AgentInterpretation, AgentRunContext
from app.agents.base import BaseAgent
from app.analytical_tools.base import AnalyticalModel
from app.production.tools import (
    BottleneckInput,
    MineLifeInput,
    ProductionSensitivityInput,
    ScenarioInput,
    ScheduleInput,
    ThroughputInput,
)


class ProductionAgentInput(AnalyticalModel):
    request: str = Field(min_length=1, max_length=4000)
    throughput: ThroughputInput | None = None
    mine_life: MineLifeInput | None = None
    schedule: ScheduleInput | None = None
    bottleneck_capacities_t_per_year: dict[str, float] | None = None
    scenarios: list[ScenarioInput] | None = None
    sensitivity: ProductionSensitivityInput | None = None
    resource_tonnes_from_reserve: float | None = Field(default=None, gt=0)


class ProductionAgentOutput(AnalyticalModel):
    summary: str
    findings: list[AgentFinding] = Field(default_factory=list)
    calculations: dict[str, dict[str, Any]] = Field(default_factory=dict)
    interpretation: AgentInterpretation | None = None


class ProductionPlanningAgent(BaseAgent):
    agent_id = "production_planning"
    role = "Production planning analyst"
    instructions = (
        "Calculate production only from supplied resource and operating assumptions. "
        "Use deterministic tools for throughput, mine life, schedules, scenario comparison, and bottlenecks."
    )
    input_schema = ProductionAgentInput
    output_schema = ProductionAgentOutput
    allowed_tools = (
        "production.throughput", "production.mine_life", "production.schedule",
        "production.bottleneck", "production.compare_scenarios", "production.sensitivity",
    )

    async def process(self, value: ProductionAgentInput, context: AgentRunContext) -> ProductionAgentOutput:
        calculations: dict[str, dict[str, Any]] = {}
        findings: list[AgentFinding] = []
        if value.throughput is not None:
            result = await self.execute_tool("production.throughput", value.throughput.model_dump(), context)
            _record(result, "Throughput was calculated from nominal capacity, availability, and utilization.", calculations, findings)
        if value.mine_life is not None:
            result = await self.execute_tool("production.mine_life", value.mine_life.model_dump(), context)
            _record(result, "Theoretical mine life was calculated from supplied ore inventory and effective feed.", calculations, findings)
        if value.schedule is not None:
            schedule_input = value.schedule
            if value.resource_tonnes_from_reserve is not None:
                schedule_input = schedule_input.model_copy(update={"ore_resource_tonnes": value.resource_tonnes_from_reserve})
            result = await self.execute_tool("production.schedule", schedule_input.model_dump(), context)
            _record(result, "An annual feed and recovered manganese schedule was calculated; resource depletion is capped.", calculations, findings)
        if value.bottleneck_capacities_t_per_year is not None:
            result = await self.execute_tool("production.bottleneck",
                {"capacities_t_per_year": value.bottleneck_capacities_t_per_year}, context)
            if result.status == "completed" and result.output is not None:
                calculations["bottleneck"] = result.output
                findings.append(AgentFinding(evidence_class="calculated",
                    statement="The limiting supplied operating capacity was identified.",
                    values={"bottleneck": result.output["bottleneck"],
                            "limiting_capacity_t_per_year": result.output["limiting_capacity_t_per_year"]},
                    source_tool=result.tool_name))
            else:
                findings.append(AgentFinding(evidence_class="warning", statement=result.error or "Bottleneck analysis failed.",
                                             source_tool=result.tool_name))
        if value.scenarios:
            result = await self.execute_tool("production.compare_scenarios",
                {"scenarios": [scenario.model_dump() for scenario in value.scenarios]}, context)
            _record(result, "Production scenarios were compared using the same throughput and recovery equations.", calculations, findings)
        if value.sensitivity is not None:
            result = await self.execute_tool("production.sensitivity", value.sensitivity.model_dump(), context)
            _record(result, "One-variable-at-a-time mine-life sensitivity was calculated.", calculations, findings)

        if value.resource_tonnes_from_reserve is not None:
            findings.append(AgentFinding(evidence_class="input",
                statement="Production inventory came from the reserve evidence agent output.",
                values={"ore_resource_tonnes": value.resource_tonnes_from_reserve}))
        if not findings:
            findings.append(AgentFinding(evidence_class="warning",
                                         statement="No production capacity or scenario inputs were supplied; no production calculation was performed."))
        completed = sum(call.status == "completed" for call in context.tool_calls)
        interpretation = await self.interpret(
            {"request": value.request, "findings": [item.model_dump(mode="json") for item in findings],
             "tool_names": sorted({call.tool_name for call in context.tool_calls})},
            AgentInterpretation, context,
        )
        return ProductionAgentOutput(
            summary=f"Completed {completed} production planning tool calls from supplied assumptions.",
            findings=findings,
            calculations=calculations,
            interpretation=interpretation,
        )


def _record(result, success_statement: str, calculations: dict[str, dict[str, Any]], findings: list[AgentFinding]) -> None:
    if result.status == "completed" and result.output is not None:
        calculations[result.tool_name.rsplit(".", 1)[-1]] = result.output
        findings.append(AgentFinding(evidence_class="calculated", statement=success_statement,
                                     values=result.output, source_tool=result.tool_name))
    else:
        findings.append(AgentFinding(evidence_class="warning", statement=result.error or "Production tool failed.",
                                     source_tool=result.tool_name))
