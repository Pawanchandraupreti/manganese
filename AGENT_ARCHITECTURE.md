# Stage 3 Agent Architecture

## Execution contract

`BaseAgent` validates structured input and output models, records execution IDs, UTC timestamps, duration, status, errors, and each tool call, and enforces an explicit allowlist of registered tools. Tool calls run through the shared registry and preserve their deterministic output and provenance. Agent state is per-run, so agent instances can serve concurrent tasks.

When configured with a real language model, a domain agent can add an `interpretation` object with evidence class `interpretation`. It receives the caller's request, structured findings, and available tool names; it cannot change calculated values. Tool citations are restricted to the names actually supplied to that interpretation. In `demo` mode, interpretation is absent and the provider clearly states that it has no model configured.

## Agents

| Agent | Responsibility | Permitted tool families |
| --- | --- | --- |
| `GeospatialAgent` | Check supplied GeoJSON and coordinates, calculate polygon area, drill-hole spacing, and optional point clusters. Invalid collars are excluded from summaries and reported. | `geospatial.*` quality and spatial analysis tools |
| `ReserveEvidenceAgent` | Summarize assays and intervals; calculate resource scenarios only when the caller supplies area, thickness, density, grade, and recovery. Preserve user assumptions and evidence limitations. | `reserve.*` grade and explicit-input resource tools |
| `ProductionPlanningAgent` | Calculate throughput, mine life, annual feed/recovered manganese schedules, supplied bottleneck capacities, and scenarios. | `production.*` calculation tools |
| `ValidationRiskAgent` | Check tool provenance, units, internal consistency, and supported arithmetic; independently recompute selected outputs and flag unsupported claims or missing evidence. | No domain tools; operates on recorded tool traces |
| `OrchestratorAgent` | Select work from structured task fields, execute independent domains concurrently, pass an explicit reserve estimate to dependent production work when requested, then validate all recorded tool calls. | No direct tools; invokes specialized agents |

## Orchestration and state

The orchestrator accepts an objective and optional structured inputs for each domain. It runs supplied independent agents concurrently, records dependencies in a plan, and reports each `AgentExecution`. Reserve-dependent production requires both tasks and an explicit resource estimate output; if that output is unavailable, the production task is marked failed rather than silently using the schedule's original inventory. Validation runs after domain tasks complete, including when a domain task failed. Domain warning findings, task errors, and validation warnings are returned in the orchestration warning list.

This is an in-process orchestration layer, not the persistent workflow DAG engine. It does not persist workflow state, stream progress, expose REST/WebSocket endpoints, retrieve documents, or certify a mineral resource or reserve. The reserve tools calculate unclassified scenarios from user-provided assumptions and do not establish geological continuity, economic viability, or a formal classification. Production results are scenario calculations, not optimized mine plans.

## Verification

Run backend tests from `backend/` with `python -m pytest -q`. The Stage 3 suite covers tool permissions, structured outputs, assumptions and limitations, independent recalculation, dependent task flow, concurrency, interpretation labeling, and demo-mode behavior.
