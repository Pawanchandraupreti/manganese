"""Reusable execution, permissions, validation, and tracing for agents."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
import json
import logging
from time import perf_counter
from datetime import datetime, timezone
from typing import Any, Type
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from app.agents.agent_models import AgentExecution, AgentRunContext, AgentStatus, AgentToolCall
from app.agents.llm import LLMProvider
from app.analytical_tools.base import AnalyticalModel, ToolExecutionResult
from app.analytical_tools.registry import get_tool
from app.database import async_session
from app.memory.service import retrieve_relevant_memories


logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    """Specialized agent with an explicit schema, tool permission set, and trace."""

    agent_id: str
    role: str
    instructions: str
    input_schema: Type[BaseModel]
    output_schema: Type[BaseModel]
    allowed_tools: tuple[str, ...]

    def __init__(self, llm_provider: LLMProvider | None = None):
        self.llm_provider = llm_provider or LLMProvider()
        for name in self.allowed_tools:
            get_tool(name)  # Fail fast on stale tool declarations.

    @abstractmethod
    async def process(self, value: BaseModel, context: AgentRunContext) -> BaseModel:
        """Perform this agent's structured domain task."""

    async def run(self, payload: dict[str, Any] | BaseModel, *, project_id: str | None = None) -> AgentExecution:
        execution_id = str(uuid4())
        started_at = datetime.now(timezone.utc)
        timer = perf_counter()
        context = AgentRunContext(execution_id, project_id=project_id)
        logger.info("Agent %s started execution %s", self.agent_id, execution_id)
        errors: list[str] = []
        output: dict[str, Any] | None = None
        status: AgentStatus = "completed"
        try:
            agent_input = self.input_schema.model_validate(payload)
            if project_id is not None:
                try:
                    async with async_session() as db:
                        query = json.dumps(agent_input.model_dump(mode="json"), ensure_ascii=False, default=str)
                        context.project_memories = await retrieve_relevant_memories(db, project_id, query, limit=8)
                except Exception:
                    logger.exception("Agent %s could not load project memory for %s", self.agent_id, project_id)
            agent_output = await self.process(agent_input, context)
            validated = self.output_schema.model_validate(agent_output)
            output = validated.model_dump(mode="json")
        except (ValidationError, ValueError, TypeError) as exc:
            status = "failed"
            errors.append(str(exc))
            logger.warning("Agent %s rejected execution %s: %s", self.agent_id, execution_id, exc)
        except Exception as exc:
            status = "failed"
            errors.append("Agent execution failed; inspect server logs for details.")
            logger.exception("Agent %s failed execution %s", self.agent_id, execution_id)
        completed_at = datetime.now(timezone.utc)
        duration_ms = max(0, round((perf_counter() - timer) * 1000))
        logger.info("Agent %s finished execution %s status=%s duration_ms=%d",
                    self.agent_id, execution_id, status, duration_ms)
        return AgentExecution(
            execution_id=execution_id,
            agent_id=self.agent_id,
            role=self.role,
            status=status,
            started_at=started_at,
            completed_at=completed_at,
            duration_ms=duration_ms,
            output=output,
            tool_calls=context.tool_calls,
            memory_context=context.project_memories,
            errors=errors,
        )

    async def execute_tool(self, name: str, payload: dict[str, Any] | BaseModel,
                           context: AgentRunContext) -> ToolExecutionResult:
        """Execute a registered tool only when its name is explicitly permitted."""
        if name not in self.allowed_tools:
            raise PermissionError(f"Agent {self.agent_id!r} is not allowed to call tool {name!r}")
        tool = get_tool(name)
        raw_input = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
        result = await asyncio.to_thread(tool.execute, payload)
        context.tool_calls.append(AgentToolCall(
            tool_name=result.tool_name,
            status=result.status,
            input=raw_input,
            output=result.output,
            provenance=result.provenance,
            duration_ms=result.duration_ms,
            error=result.error,
        ))
        logger.info("Agent %s called tool %s status=%s duration_ms=%d",
                    self.agent_id, name, result.status, result.duration_ms)
        return result

    async def interpret(self, evidence: dict[str, Any], interpretation_schema: Type[AnalyticalModel],
                        context: AgentRunContext | None = None) -> AnalyticalModel | None:
        """Request a labeled interpretation when a real LLM provider is configured.

        Demo mode intentionally returns no interpretation. Numeric outputs must
        come from deterministic tools and are never copied from generated text.
        """
        if self.llm_provider.provider == "demo":
            return None
        try:
            if context and context.project_memories:
                evidence = {**evidence, "project_memory_context": context.project_memories}
            generated = await self.llm_provider.generate_structured(
                prompt=("Interpret only the supplied evidence. Do not calculate, invent measurements, "
                        "or claim certification. Keep recommendations and limitations explicit.\n"
                        f"Evidence JSON:\n{json.dumps(evidence, ensure_ascii=False, default=str)}"),
                system_prompt=self.instructions,
                response_schema=interpretation_schema.model_json_schema(),
                project_id=context.project_id if context else None,
                agent_id=self.agent_id,
            )
            validated = interpretation_schema.model_validate(generated)
            if hasattr(validated, "cited_tool_names"):
                valid_names = set(evidence.get("tool_names", []))
                validated = validated.model_copy(update={
                    "cited_tool_names": [name for name in validated.cited_tool_names if name in valid_names]
                })
            return validated
        except Exception:
            logger.exception("Agent %s could not produce optional interpretation", self.agent_id)
            return None
