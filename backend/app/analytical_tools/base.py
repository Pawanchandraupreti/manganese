"""Shared execution contract for deterministic analytical tools."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from time import perf_counter
from typing import Any, Callable, Literal, Type

from pydantic import BaseModel, ConfigDict, Field, ValidationError

logger = logging.getLogger(__name__)


class AnalyticalModel(BaseModel):
    """Base schema that rejects NaN and infinity as physical inputs/results."""

    model_config = ConfigDict(allow_inf_nan=False)


class ToolProvenance(AnalyticalModel):
    """Inputs, units, and method needed to audit a calculation."""

    result_kind: Literal["calculated"] = "calculated"
    method: str
    formulas: list[str] = Field(default_factory=list)
    input_units: dict[str, str] = Field(default_factory=dict)
    output_units: dict[str, str] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    inputs: dict[str, Any] = Field(default_factory=dict)


class ToolOutcome(AnalyticalModel):
    output: BaseModel
    provenance: ToolProvenance


class ToolExecutionResult(AnalyticalModel):
    tool_name: str
    status: Literal["completed", "failed"]
    duration_ms: int
    output: dict[str, Any] | None = None
    provenance: ToolProvenance | None = None
    error: str | None = None


ToolHandler = Callable[[BaseModel], ToolOutcome]


@dataclass(frozen=True)
class AnalyticalTool:
    """A validated, timed, provenance-producing deterministic function."""

    name: str
    description: str
    input_schema: Type[BaseModel]
    output_schema: Type[BaseModel]
    handler: ToolHandler

    def execute(self, payload: dict[str, Any] | BaseModel) -> ToolExecutionResult:
        started = perf_counter()
        try:
            tool_input = self.input_schema.model_validate(payload)
            outcome = self.handler(tool_input)
            output = self.output_schema.model_validate(outcome.output)
            return ToolExecutionResult(
                tool_name=self.name,
                status="completed",
                duration_ms=max(0, round((perf_counter() - started) * 1000)),
                output=output.model_dump(mode="json"),
                provenance=outcome.provenance,
            )
        except ValidationError as exc:
            error = f"Input or output validation failed: {exc.errors(include_input=False)}"
        except (ValueError, TypeError, ArithmeticError) as exc:
            error = str(exc)
        except Exception:
            # Keep internal tracebacks in server logs, not analytical responses.
            logger.exception("Unexpected error executing analytical tool %s", self.name)
            error = "Tool execution failed; inspect server logs for details."
        return ToolExecutionResult(
            tool_name=self.name,
            status="failed",
            duration_ms=max(0, round((perf_counter() - started) * 1000)),
            error=error,
        )
