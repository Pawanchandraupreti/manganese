"""Structured orchestration for concurrent domain agents and validation."""

import asyncio
import inspect
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import Field

from app.agents.agent_models import AgentExecution, AgentRunContext, AgentStatus
from app.agents.base import BaseAgent
from app.agents.geospatial_agent import GeospatialAgent, GeospatialAgentInput
from app.agents.llm import LLMProvider
from app.agents.production_agent import ProductionAgentInput, ProductionPlanningAgent
from app.agents.reserve_agent import ReserveAgentInput, ReserveEvidenceAgent
from app.agents.validation_agent import ValidationAgentInput, ValidationRiskAgent
from app.analytical_tools.base import AnalyticalModel


class OrchestrationInput(AnalyticalModel):
    objective: str = Field(min_length=1, max_length=4000)
    geospatial: GeospatialAgentInput | None = None
    reserve: ReserveAgentInput | None = None
    production: ProductionAgentInput | None = None
    use_reserve_estimate_for_production: bool = False
    unsupported_claims: list[str] = Field(default_factory=list)
    known_missing_evidence: list[str] = Field(default_factory=list)


class TaskPlanItem(AnalyticalModel):
    agent_id: str
    purpose: str
    depends_on: list[str] = Field(default_factory=list)
    state: AgentStatus


class OrchestrationOutput(AnalyticalModel):
    objective: str
    overall_status: Literal["completed", "partial", "failed"]
    plan: list[TaskPlanItem]
    agent_executions: dict[str, AgentExecution]
    validation_execution: AgentExecution | None = None
    final_summary: str
    warnings: list[str] = Field(default_factory=list)


class OrchestratorAgent(BaseAgent):
    agent_id = "orchestrator"
    role = "Analysis orchestrator"
    instructions = (
        "Select specialized agents from structured task inputs, execute independent tasks concurrently, "
        "pass explicit resource outputs to dependent production tasks, and validate all tool traces."
    )
    input_schema = OrchestrationInput
    output_schema = OrchestrationOutput
    allowed_tools: tuple[str, ...] = ()

    def __init__(self, llm_provider: LLMProvider | None = None):
        super().__init__(llm_provider)
        self.geospatial_agent = GeospatialAgent(llm_provider)
        self.reserve_agent = ReserveEvidenceAgent(llm_provider)
        self.production_agent = ProductionPlanningAgent(llm_provider)
        self.validation_agent = ValidationRiskAgent(llm_provider)

    async def process(self, value: OrchestrationInput, context: AgentRunContext) -> OrchestrationOutput:
        if not any((value.geospatial, value.reserve, value.production)):
            raise ValueError("Provide at least one structured geospatial, reserve, or production task")
        if value.use_reserve_estimate_for_production and (value.reserve is None or value.production is None):
            raise ValueError("Reserve-dependent production requires both reserve and production task inputs")
        if value.use_reserve_estimate_for_production and not (value.production.schedule or value.production.mine_life):
            raise ValueError("Reserve-dependent production requires a schedule or mine-life calculation")

        executions: dict[str, AgentExecution] = {}
        dependencies: dict[str, list[str]] = {}
        independent: dict[str, asyncio.Task] = {}

        if value.geospatial is not None:
            dependencies[self.geospatial_agent.agent_id] = []
            independent[self.geospatial_agent.agent_id] = asyncio.create_task(
                _run_with_project_memory(self.geospatial_agent, value.geospatial, context.project_id))
        if value.reserve is not None:
            dependencies[self.reserve_agent.agent_id] = []
            independent[self.reserve_agent.agent_id] = asyncio.create_task(
                _run_with_project_memory(self.reserve_agent, value.reserve, context.project_id))
        if value.production is not None and not value.use_reserve_estimate_for_production:
            dependencies[self.production_agent.agent_id] = []
            independent[self.production_agent.agent_id] = asyncio.create_task(
                _run_with_project_memory(self.production_agent, value.production, context.project_id))

        if independent:
            results = await asyncio.gather(*independent.values(), return_exceptions=True)
            for (agent_id, _), result in zip(independent.items(), results, strict=True):
                if isinstance(result, Exception):
                    executions[agent_id] = _failed_execution(agent_id, _agent_role(agent_id), str(result))
                else:
                    executions[agent_id] = result

        if value.production is not None and value.use_reserve_estimate_for_production:
            reserve_execution = executions.get(self.reserve_agent.agent_id)
            resource_tonnes = _extract_resource_tonnes(reserve_execution)
            dependencies[self.production_agent.agent_id] = [self.reserve_agent.agent_id]
            if resource_tonnes is None:
                executions[self.production_agent.agent_id] = _failed_execution(
                    self.production_agent.agent_id,
                    self.production_agent.role,
                    "Reserve dependency did not produce an explicit ore_tonnes estimate.",
                )
            else:
                production_input = value.production.model_copy(
                    update={"resource_tonnes_from_reserve": resource_tonnes}
                )
                try:
                    executions[self.production_agent.agent_id] = await _run_with_project_memory(
                        self.production_agent, production_input, context.project_id)
                except Exception as exc:
                    executions[self.production_agent.agent_id] = _failed_execution(
                        self.production_agent.agent_id, self.production_agent.role, str(exc)
                    )

        all_tool_calls = [call for execution in executions.values() for call in execution.tool_calls]
        validation_input = ValidationAgentInput(
            tool_calls=all_tool_calls,
            unsupported_claims=value.unsupported_claims,
            known_missing_evidence=value.known_missing_evidence,
        )
        validation = await _run_with_project_memory(self.validation_agent, validation_input, context.project_id)

        plan = [
            TaskPlanItem(agent_id=agent_id, purpose=_agent_purpose(agent_id),
                         depends_on=dependencies.get(agent_id, []), state=execution.status)
            for agent_id, execution in executions.items()
        ]
        plan.append(TaskPlanItem(agent_id=self.validation_agent.agent_id,
                                 purpose="Independently validate tool outputs and evidence limits.",
                                 depends_on=list(executions), state=validation.status))
        warnings = [error for execution in executions.values() for error in execution.errors]
        for execution in executions.values():
            if execution.output:
                warnings.extend(
                    finding.get("statement", "Domain agent reported a warning.")
                    for finding in execution.output.get("findings", [])
                    if finding.get("evidence_class") == "warning"
                )
        if validation.output:
            validation_status = validation.output.get("overall_status")
            if validation_status in {"warning", "failed"}:
                warnings.append(validation.output.get("summary", "Validation reported issues."))
        completed_count = sum(execution.status == "completed" for execution in executions.values())
        failed_count = sum(execution.status != "completed" for execution in executions.values())
        if completed_count == 0 or (validation.status == "failed" and failed_count == 0):
            overall = "failed"
        elif failed_count or (validation.output and validation.output.get("overall_status") == "failed"):
            overall = "partial"
        else:
            overall = "completed"
        summaries = [
            execution.output.get("summary", f"{agent_id} {execution.status}")
            if execution.output else f"{agent_id} {execution.status}"
            for agent_id, execution in executions.items()
        ]
        final_summary = "; ".join(summaries)
        if validation.output:
            final_summary += f" Validation: {validation.output.get('summary', 'completed')}."
        return OrchestrationOutput(
            objective=value.objective,
            overall_status=overall,
            plan=plan,
            agent_executions=executions,
            validation_execution=validation,
            final_summary=final_summary,
            warnings=warnings,
        )


def _extract_resource_tonnes(execution: AgentExecution | None) -> float | None:
    if execution is None or execution.status != "completed" or execution.output is None:
        return None
    estimate = execution.output.get("calculations", {}).get("resource_estimate", {}).get("estimate", {})
    value = estimate.get("ore_tonnes")
    return float(value) if value is not None else None


async def _run_with_project_memory(agent: BaseAgent, payload, project_id: str | None):
    """Keep custom/test agent runners compatible while passing project context to real agents."""
    parameters = inspect.signature(agent.run).parameters.values()
    if project_id is not None and any(parameter.name == "project_id" for parameter in parameters):
        return await agent.run(payload, project_id=project_id)
    return await agent.run(payload)


def _agent_role(agent_id: str) -> str:
    return {
        "geospatial_analyst": "Geospatial analyst",
        "reserve_evidence": "Reserve evidence analyst",
        "production_planning": "Production planning analyst",
    }.get(agent_id, "Specialized analyst")


def _agent_purpose(agent_id: str) -> str:
    return {
        "geospatial_analyst": "Analyze only the supplied boundary and collar coordinates.",
        "reserve_evidence": "Calculate assay statistics and resource scenarios from supplied evidence.",
        "production_planning": "Calculate throughput, schedules, constraints, and scenarios.",
    }.get(agent_id, "Execute the structured domain task.")


def _failed_execution(agent_id: str, role: str, error: str) -> AgentExecution:
    now = datetime.now(timezone.utc)
    return AgentExecution(
        execution_id=str(uuid4()), agent_id=agent_id, role=role, status="failed",
        started_at=now, completed_at=now, duration_ms=0, errors=[error],
    )
