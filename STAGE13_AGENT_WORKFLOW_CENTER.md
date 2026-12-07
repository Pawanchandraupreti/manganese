# Stage 13 — Agent Workflow Center

## Delivered

- Added a project Agent workflows tab with a DAG workflow designer. Users choose specialized agents, provide schema-shaped JSON inputs, define dependencies, set retries and concurrency, and optionally pause a task for human approval.
- Added project workflow history and a selected-run view with status, task progress, dependencies, agent assignments, attempts, durations, timestamps, errors, task outputs, and final workflow result.
- Connected live run state to the authenticated workflow WebSocket. The page reconnects automatically and retains HTTP polling as a recovery path.
- Added approve/decline and cancel controls for project writers; viewers can inspect runs and live state without write controls.
- Added per-workflow execution trace API data for ordered agent logs, deterministic tool calls and their inputs/outputs, and validation summaries/checks. Trace reads enforce project access.
- Fixed workflow engine log association so stable DAG task names resolve to persisted agent-task IDs; logs now attach to the correct task records and are queryable in observability traces.

## Verification

- Frontend `npm run build` passed (TypeScript and Vite production build). Vite continues to report the large MapLibre explorer bundle warning.
- Focused workflow API and engine tests passed: `10 passed`, including approval, cancellation rules, history, WebSocket reconnect snapshot, task trace association, dependencies, and scheduler behavior.
- Full backend suite passed: `51 passed`, with two third-party deprecation warnings.
- No dependencies changed; npm audit was not rerun (Stage 11 audit reported zero vulnerabilities).

## Limits

- Agent task inputs are structured JSON and must conform to the selected agent's input schema. The UI shows examples and surfaces API validation errors.
- Activity updates are live over WebSocket when connected; periodic HTTP polling provides the reconnect and fallback path.
- The workflow result reflects the configured agent implementations and available deterministic tools. Model interpretation depends on the configured LLM provider; the UI displays structured outputs and does not invent a synthesis when one is unavailable.
