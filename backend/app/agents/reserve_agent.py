"""Agent that summarizes assays and computes explicitly supplied resource cases."""

from typing import Any

from pydantic import Field

from app.agents.agent_models import AgentFinding, AgentInterpretation, AgentRunContext
from app.agents.base import BaseAgent
from app.analytical_tools.base import AnalyticalModel
from app.reserves.tools import DrillHoleSamples, ResourceInput, SampleInterval


class ReserveAgentInput(AnalyticalModel):
    request: str = Field(min_length=1, max_length=4000)
    assay_grades_mn_percent: list[float | None] | None = None
    sample_intervals: list[SampleInterval] | None = None
    drill_holes: list[DrillHoleSamples] | None = None
    resource_inputs: ResourceInput | None = None
    resource_scenarios: dict[str, ResourceInput] | None = None
    sensitivity_variation_percent: float | None = Field(default=None, ge=0, le=100)
    user_assumptions: list[str] = Field(default_factory=list)


class ReserveAgentOutput(AnalyticalModel):
    summary: str
    findings: list[AgentFinding] = Field(default_factory=list)
    calculations: dict[str, dict[str, Any]] = Field(default_factory=dict)
    user_assumptions: list[str] = Field(default_factory=list)
    interpretation: AgentInterpretation | None = None
    limitations: list[str] = Field(default_factory=lambda: [
        "Outputs are scenario calculations and do not establish a certified mineral resource or reserve.",
        "No geological continuity, economic viability, or spatial interpolation is inferred by these tools.",
    ])


class ReserveEvidenceAgent(BaseAgent):
    agent_id = "reserve_evidence"
    role = "Reserve evidence analyst"
    instructions = (
        "Evaluate only the supplied assay, drill-hole, and geological inputs. Never invent measurements. "
        "All tonnage and grade values must come from deterministic tools and remain unclassified scenarios."
    )
    input_schema = ReserveAgentInput
    output_schema = ReserveAgentOutput
    allowed_tools = (
        "reserve.grade_statistics", "reserve.weighted_grade", "reserve.drill_hole_summary",
        "reserve.resource_estimate", "reserve.resource_scenarios", "reserve.sensitivity",
    )

    async def process(self, value: ReserveAgentInput, context: AgentRunContext) -> ReserveAgentOutput:
        calculations: dict[str, dict[str, Any]] = {}
        findings: list[AgentFinding] = []
        if value.assay_grades_mn_percent is not None:
            result = await self.execute_tool("reserve.grade_statistics",
                                             {"grades_mn_percent": value.assay_grades_mn_percent}, context)
            if result.status == "completed" and result.output is not None:
                calculations["grade_statistics"] = result.output
                findings.append(AgentFinding(
                    evidence_class="calculated",
                    statement="Mn grade statistics were calculated from supplied non-missing assay values.",
                    values=result.output, source_tool=result.tool_name,
                ))
            else:
                findings.append(AgentFinding(evidence_class="warning",
                                             statement=result.error or "Grade statistics could not be calculated.",
                                             source_tool=result.tool_name))

        if value.sample_intervals:
            result = await self.execute_tool("reserve.weighted_grade",
                                             {"intervals": [item.model_dump() for item in value.sample_intervals]}, context)
            if result.status == "completed" and result.output is not None:
                calculations["weighted_grade"] = result.output
                findings.append(AgentFinding(evidence_class="calculated",
                                             statement="Sample-length-weighted Mn grade was calculated from supplied intervals.",
                                             values=result.output, source_tool=result.tool_name))
            else:
                findings.append(AgentFinding(evidence_class="warning",
                                             statement=result.error or "Weighted grade calculation failed.",
                                             source_tool=result.tool_name))

        if value.drill_holes:
            result = await self.execute_tool("reserve.drill_hole_summary",
                {"holes": [hole.model_dump() for hole in value.drill_holes]}, context)
            if result.status == "completed" and result.output is not None:
                calculations["drill_hole_summary"] = result.output
                findings.append(AgentFinding(evidence_class="calculated",
                                             statement="Sample counts and Mn grade summaries were grouped by supplied drill-hole ID.",
                                             values={"hole_count": result.output["hole_count"],
                                                     "total_sample_count": result.output["total_sample_count"]},
                                             source_tool=result.tool_name))
            else:
                findings.append(AgentFinding(evidence_class="warning",
                                             statement=result.error or "Drill-hole summary failed.",
                                             source_tool=result.tool_name))

        if value.resource_inputs is not None:
            result = await self.execute_tool("reserve.resource_estimate",
                                             value.resource_inputs.model_dump(), context)
            if result.status == "completed" and result.output is not None:
                calculations["resource_estimate"] = result.output
                findings.append(AgentFinding(evidence_class="calculated",
                                             statement="A potential resource scenario was calculated from explicit user inputs; it is unclassified.",
                                             values=result.output["estimate"], source_tool=result.tool_name))
                if value.sensitivity_variation_percent is not None:
                    sensitivity_input = {"base": value.resource_inputs.model_dump(),
                                         "variation_percent": value.sensitivity_variation_percent}
                    sensitivity = await self.execute_tool("reserve.sensitivity", sensitivity_input, context)
                    if sensitivity.status == "completed" and sensitivity.output is not None:
                        calculations["sensitivity"] = sensitivity.output
                        findings.append(AgentFinding(evidence_class="calculated",
                                                     statement="One-variable-at-a-time resource sensitivity was calculated.",
                                                     values={"variation_percent": value.sensitivity_variation_percent},
                                                     source_tool=sensitivity.tool_name))
                    else:
                        findings.append(AgentFinding(evidence_class="warning",
                                                     statement=sensitivity.error or "Sensitivity calculation failed.",
                                                     source_tool=sensitivity.tool_name))
            else:
                findings.append(AgentFinding(evidence_class="warning",
                                             statement=result.error or "Resource scenario calculation failed.",
                                             source_tool=result.tool_name))
        elif value.resource_scenarios is None:
            findings.append(AgentFinding(evidence_class="warning",
                                         statement="No area, thickness, density, grade, and recovery inputs were supplied; resource tonnage was not calculated."))

        if value.resource_scenarios is not None:
            result = await self.execute_tool("reserve.resource_scenarios",
                {"scenarios": {name: params.model_dump() for name, params in value.resource_scenarios.items()}}, context)
            if result.status == "completed" and result.output is not None:
                calculations["resource_scenarios"] = result.output
                findings.append(AgentFinding(evidence_class="calculated",
                                             statement="Low/base/high resource calculations used caller-provided scenario values.",
                                             values={"scenario_names": sorted(result.output["estimates"])},
                                             source_tool=result.tool_name))
            else:
                findings.append(AgentFinding(evidence_class="warning",
                                             statement=result.error or "Resource scenario comparison failed.",
                                             source_tool=result.tool_name))

        findings.extend(AgentFinding(evidence_class="assumption", statement=assumption)
                        for assumption in value.user_assumptions)
        if not findings:
            findings.append(AgentFinding(evidence_class="warning",
                                         statement="No assay or resource inputs were supplied; no reserve calculation was performed."))
        completed = sum(call.status == "completed" for call in context.tool_calls)
        interpretation = await self.interpret(
            {"request": value.request, "findings": [item.model_dump(mode="json") for item in findings],
             "limitations": ["Calculations are unclassified scenarios, not certified resources or reserves."],
             "tool_names": sorted({call.tool_name for call in context.tool_calls})},
            AgentInterpretation, context,
        )
        return ReserveAgentOutput(
            summary=f"Completed {completed} reserve evidence tool calls using the supplied geological inputs.",
            findings=findings,
            calculations=calculations,
            user_assumptions=value.user_assumptions,
            interpretation=interpretation,
        )
