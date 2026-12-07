# API reference

All REST routes use `/api/v1`. FastAPI's interactive Swagger UI and OpenAPI JSON are available at `/docs` and `/openapi.json` from the backend service. In Compose, the backend port is bound to host loopback by default (`http://localhost:8000/docs`). Request and response schemas in OpenAPI are authoritative.

Except registration, login, and health, the REST API requires `Authorization: Bearer <access_token>`. Project-scoped routes verify owner/member access; write routes require owner/editor access. Administrative observability routes apply their own role check. Uploads are multipart requests and processing is asynchronous.

## Health and authentication

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/v1/health` | Database readiness |
| POST | `/api/v1/auth/register` | Register user |
| POST | `/api/v1/auth/login` | Obtain access token |
| POST | `/api/v1/auth/logout` | Client logout acknowledgement; token is not revoked server-side |
| GET, PATCH | `/api/v1/auth/me` | Read profile; update display name |

## Projects and uploaded datasets

| Method | Route | Purpose |
|---|---|---|
| GET, POST | `/api/v1/projects` | List accessible projects; create project |
| GET, PATCH, DELETE | `/api/v1/projects/{project_id}` | Read, update, or guarded deletion |
| GET | `/api/v1/projects/{project_id}/summary` | Project counts and membership |
| GET, POST | `/api/v1/projects/{project_id}/datasets` | List or upload dataset |
| GET, DELETE | `/api/v1/datasets/{dataset_id}` | Read processing state or delete |
| GET | `/api/v1/datasets/{dataset_id}/data` | Read normalized output |
| GET | `/api/v1/datasets/{dataset_id}/original` | Download retained original |

## Geospatial and geological evidence

| Method | Route | Purpose |
|---|---|---|
| GET, POST | `/api/v1/projects/{project_id}/mining-areas` | List or create boundary |
| GET, PATCH, DELETE | `/api/v1/mining-areas/{area_id}` | Read, update, or remove boundary |
| GET, POST | `/api/v1/projects/{project_id}/spatial-layers` | List or create GeoJSON layer |
| GET, PATCH, DELETE | `/api/v1/spatial-layers/{layer_id}` | Read, update, or remove layer |
| POST | `/api/v1/projects/{project_id}/geospatial/analyze` | Run geospatial analysis |
| GET, POST | `/api/v1/projects/{project_id}/drill-holes` | List or create collar |
| GET, PATCH, DELETE | `/api/v1/drill-holes/{drill_hole_id}` | Read, update, or remove collar |
| GET, POST | `/api/v1/drill-holes/{drill_hole_id}/samples` | List or add sample interval |
| GET, PATCH, DELETE | `/api/v1/samples/{sample_id}` | Read, update, or remove sample |
| GET, POST | `/api/v1/projects/{project_id}/reserve-assessments` | List or save scenario assessment |
| GET, DELETE | `/api/v1/reserve-assessments/{assessment_id}` | Read or remove assessment |
| GET | `/api/v1/tools` | List exposed deterministic tools |
| POST | `/api/v1/tools/{tool_name}/execute` | Execute an exposed analytical tool |

## Knowledge and project memory

| Method | Route | Purpose |
|---|---|---|
| GET, POST | `/api/v1/projects/{project_id}/knowledge/documents` | List or upload document |
| GET, DELETE | `/api/v1/knowledge/documents/{document_id}` | Read or delete document |
| GET | `/api/v1/knowledge/documents/{document_id}/original` | Download original document |
| POST | `/api/v1/projects/{project_id}/knowledge/search` | Search project passages with citations |
| GET, POST | `/api/v1/projects/{project_id}/memories` | List or create memory |
| GET | `/api/v1/projects/{project_id}/memories/relevant` | Retrieve relevant project memories |
| GET, PATCH, DELETE | `/api/v1/memories/{memory_id}` | Read, update, or delete memory |

## Production scenarios and reports

| Method | Route | Purpose |
|---|---|---|
| GET, POST | `/api/v1/projects/{project_id}/production/scenarios` | List or create scenario |
| GET, PATCH, DELETE | `/api/v1/production/scenarios/{scenario_id}` | Read, update, or remove scenario |
| POST | `/api/v1/production/scenarios/{scenario_id}/calculate` | Calculate scenario |
| POST | `/api/v1/projects/{project_id}/production/scenarios/compare` | Compare supplied scenarios |
| GET, POST | `/api/v1/projects/{project_id}/reports` | List or generate report |
| GET, DELETE | `/api/v1/reports/{report_id}` | Read or remove report |
| GET | `/api/v1/reports/{report_id}/pdf` | Export report as PDF |

## Workflows and observability

| Method | Route | Purpose |
|---|---|---|
| GET, POST | `/api/v1/projects/{project_id}/workflows` | List or launch workflow |
| GET | `/api/v1/workflows/{workflow_id}` | Read persisted execution state |
| GET | `/api/v1/workflows/{workflow_id}/trace` | Read logs, tools, validations |
| POST | `/api/v1/workflows/{workflow_id}/cancel` | Cancel run |
| POST | `/api/v1/workflows/{workflow_id}/tasks/{task_id}/approval` | Approve/decline checkpoint |
| WebSocket | `/api/v1/workflows/{workflow_id}/ws?token={access_token}` | Stream workflow snapshots/events |
| GET | `/api/v1/observability/summary` | Admin system summary |
| GET | `/api/v1/observability/api-errors` | Admin API-error records |
| GET | `/api/v1/observability/llm-calls` | Admin LLM usage records |
| GET | `/api/v1/projects/{project_id}/observability/summary` | Project observability summary |
| GET | `/api/v1/projects/{project_id}/observability/workflows` | Project workflow history |
| GET | `/api/v1/projects/{project_id}/observability/agents` | Project agent activity |
| GET | `/api/v1/projects/{project_id}/observability/tools` | Project tool history |
| GET | `/api/v1/projects/{project_id}/observability/logs` | Project logs |
| GET | `/api/v1/projects/{project_id}/observability/validations` | Project validation history |
| GET | `/api/v1/projects/{project_id}/observability/api-errors` | Project API errors |
| GET | `/api/v1/projects/{project_id}/observability/llm-calls` | Project provider usage |
| GET | `/api/v1/settings/runtime` | Authenticated secret-safe runtime status |

### Workflow request shape

`POST /api/v1/projects/{project_id}/workflows` accepts a `definition` object with a workflow `name`, a list of `nodes`, and optional `max_concurrency`. Each node contains `task_id`, `agent_type`, `input_data`, `depends_on`, retry/timeout settings, and optional approval requirement. [demo_workflow.json](examples/demo_workflow.json) is a complete request body. The WebSocket uses a query-string token because browser WebSocket clients do not support arbitrary Authorization headers; use TLS and avoid logging full query strings.
