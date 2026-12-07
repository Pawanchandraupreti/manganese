# Persistent Workflow Engine

Stage 4 adds an asynchronous DAG executor in `backend/app/agents/workflow/`. `WorkflowDefinition` validates unique task IDs, known dependencies, and acyclic graphs before a workflow can be stored. Nodes identify one specialized agent, structured input, dependencies, retry limit, timeout, and optional human approval checkpoint. Maximum concurrency is configurable per definition and capped at 32.

## Scheduling and persistence

The engine schedules ready nodes concurrently with `asyncio`, and only releases dependent nodes after all prerequisites complete. Inputs may reference upstream outputs with a JSON object such as `{"$ref":"reserve.output.calculations.resource_estimate"}`. Each transition is persisted to `workflow_executions` and `agent_tasks`; attempts are persisted on each task. Task changes and retry failures are written to `agent_logs`. Agent tool calls are saved in `tool_executions`, and a deterministic validation report is saved in `validation_results` after every task that produced tool traces.

Tasks support `pending`, `ready`, `running`, `retrying`, `waiting_for_approval`, `completed`, `failed`, and `cancelled` states. Timeouts are enforced with `asyncio.wait_for`. Retries are bounded from 0 to 5. A failed prerequisite cancels its dependent tasks, while unrelated tasks continue. Running workflows interrupted by a process restart are recovered from persisted definitions and task state on application startup. Graceful shutdown returns in-flight work to a recoverable state; user-requested cancellation remains terminal.

Tasks marked `requires_approval` pause at `waiting_for_approval`; an authorized project editor or owner can approve or decline the task. Approval resumes the persisted graph. Declining fails that task and prevents dependent tasks from running.

## API

All routes require a valid bearer token except the WebSocket, which accepts the same JWT as a `token` query parameter because browser WebSocket clients cannot set the usual authorization header.

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/v1/projects/{project_id}/workflows` | Validate, persist, and start a workflow (`202 Accepted`) |
| `GET` | `/api/v1/projects/{project_id}/workflows` | List persisted workflow state for a project |
| `GET` | `/api/v1/workflows/{workflow_id}` | Retrieve current state or execution history after reconnect |
| `POST` | `/api/v1/workflows/{workflow_id}/cancel` | Cancel an in-process workflow |
| `POST` | `/api/v1/workflows/{workflow_id}/tasks/{task_id}/approval` | Approve or decline a checkpoint |
| `WS` | `/api/v1/workflows/{workflow_id}/ws?token={jwt}` | Receive an initial current-state snapshot and subsequent state updates |

Project owners and members with `owner` or `editor` roles may start, cancel, or approve workflows. Viewers may read and reconnect. WebSocket clients receive a fresh persisted snapshot on connection, followed by state events for tasks and workflow transitions.

## Operational boundary

Workflow execution and WebSocket fanout are in-process. Database state survives restarts and running workflows are resumed at startup, but a multi-worker deployment needs a shared task queue and cross-process event broker for reliable horizontal scaling. The HTTP/WebSocket layer is intentionally limited to workflow lifecycle in this stage; project, dataset, and other domain APIs are separate stages.

## Verification

Run `python -m pytest -q` from `backend/`. The Stage 4 tests exercise DAG validation, actual parallel execution, output references, retries, timeout and dependency failure, cancellation, approval and resume, persisted tool/validation logs, startup recovery, and WebSocket reconnect snapshots/events.
