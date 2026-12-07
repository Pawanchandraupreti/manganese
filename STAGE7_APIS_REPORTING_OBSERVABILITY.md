# Stage 7: Domain APIs, Reporting, and Observability

Stage 7 completes the backend domain API inventory with persisted production scenarios, project reports, PDF export, and read-only observability. Project routes from Stages 5–6 remain mounted for projects, datasets, geospatial evidence, knowledge documents, project memory, and workflows.

## Production scenarios

Production endpoints use the existing deterministic production tools. Owners and editors can create, edit, calculate, and delete scenarios; project members can read and compare supplied scenarios.

| Method | Route | Purpose |
| --- | --- | --- |
| POST, GET | /api/v1/projects/{project_id}/production/scenarios | Create a draft or list project scenarios |
| GET, PATCH, DELETE | /api/v1/production/scenarios/{scenario_id} | Read, edit, or delete a scenario |
| POST | /api/v1/production/scenarios/{scenario_id}/calculate | Calculate and persist a scenario result |
| POST | /api/v1/projects/{project_id}/production/scenarios/compare | Compare supplied scenarios deterministically |

Calculations persist their inputs, results, formulas, units, and assumptions. Edits to calculation inputs clear stale results and return the scenario to draft. Results remain planning scenarios and are explicitly not represented as certified reserves or forecasts.

## Reports

POST /api/v1/projects/{project_id}/reports builds and stores a report from persisted project state. It includes project and dataset summaries, mining areas and layers, drill-hole and sample evidence, deterministic grade statistics, saved reserve and production scenarios, assumptions with provenance, uncertainty and validation records, actual retrieved or workflow-saved document citations, recommendations, and limitations. Missing evidence is reported as missing; the report does not infer resource quantities from assays alone.

The JSON content is retained in the reports table. A PDF is generated with ReportLab and written atomically under UPLOAD_DIR/reports/{project_id}/. Report history, details, download, and deletion are exposed by:

- GET /api/v1/projects/{project_id}/reports
- GET /api/v1/reports/{report_id}
- GET /api/v1/reports/{report_id}/pdf
- DELETE /api/v1/reports/{report_id}

Recommendations are transparent deterministic rules. They are not LLM conclusions.

## Observability

Project members can read persisted workflow history, agent task inputs/outputs and statuses, retries, durations, tool inputs/outputs and durations, agent logs, validation checks, LLM provider/model calls, and token usage where the provider response supplies token counts.

| Method | Route | Purpose |
| --- | --- | --- |
| GET | /api/v1/projects/{project_id}/observability/summary | Project execution, validation, LLM, and API-error metrics |
| GET | /api/v1/projects/{project_id}/observability/workflows | Workflow history |
| GET | /api/v1/projects/{project_id}/observability/agents | Agent task history and errors |
| GET | /api/v1/projects/{project_id}/observability/tools | Deterministic tool execution history |
| GET | /api/v1/projects/{project_id}/observability/logs | Workflow agent logs |
| GET | /api/v1/projects/{project_id}/observability/llm-calls | Project LLM calls and available token counts |
| GET | /api/v1/observability/summary | System-wide summary (admin only) |
| GET | /api/v1/observability/llm-calls | System-wide LLM calls (admin only) |
| GET | /api/v1/observability/api-errors | System-wide API errors (admin only) |

The API middleware records API responses with status 4xx or 5xx using method, path, status, optional user ID, and project ID when present in the URL. It does not store request bodies or query strings. Real provider requests record provider, model, status, duration, and input/output tokens when returned by the provider. Demo mode makes no provider request and is not counted as an LLM call. Provider telemetry is best-effort and never changes the result of an LLM request.

## Database and verification

Alembic revision 4b2d8f6a1c30 adds the llm_calls and api_error_events tables. Run backend tests from backend/ using python -m pytest -q. Stage 7 tests cover persisted scenario lifecycle and math provenance, authorization, report contents and PDF output, execution history, token metrics, and API-error event persistence.
