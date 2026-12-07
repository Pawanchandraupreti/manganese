# Architecture

## Runtime topology

```mermaid
flowchart LR
  Browser[Browser: React + TypeScript]
  Nginx[Nginx static site and same-origin API/WebSocket proxy]
  API[FastAPI application]
  DB[(PostgreSQL database)]
  Files[(Uploads and local workflow data volumes)]
  LLM[Optional external LLM provider]
  Browser -->|HTTP / WebSocket| Nginx
  Nginx -->|/api/ and WebSocket upgrade| API
  API --> DB
  API --> Files
  API -. optional interpretation .-> LLM
```

Docker Compose provides Nginx, the FastAPI backend, and PostgreSQL/PostGIS. Nginx serves the Vite-built static frontend and proxies `/api/` requests (including workflow WebSocket upgrades) to FastAPI. In local development, Vite proxies API and WebSocket traffic to the backend. Host ports default to loopback; the database is not published to the host.

## Backend components

- **API and configuration:** `backend/app/main.py`, `config.py`, and `database.py`; Pydantic Settings reads environment variables and `.env`. Production startup checks distinct non-placeholder secrets. Development startup creates local SQLite tables; production container startup runs Alembic migrations before Uvicorn.
- **Authentication and access:** bcrypt password hashes, JWT bearer tokens, authenticated APIs, project ownership and membership checks, and owner/editor/viewer project permissions.
- **Evidence and analysis:** project, dataset, geology, geospatial, reserve, and production modules validate input and call deterministic tools. Shapely and PyProj handle vector geometry and CRS transformations. PostgreSQL stores application records; geometry is currently stored as validated GeoJSON/JSON rather than queried through PostGIS spatial columns.
- **Knowledge:** documents are extracted and chunked; local sparse deterministic feature-hash vectors and source excerpts are stored in SQL for citation-grounded project search. ChromaDB is a declared dependency but is not the active retrieval store.
- **Agents and workflows:** Geospatial Analyst, Reserve Evidence, Production Planning, Validation/Risk, and Orchestrator agents have typed contracts. The DAG scheduler persists workflow/task transitions, runs independent nodes concurrently, retries eligible tasks, checkpoints tool outputs, and streams progress over authenticated WebSockets. Scheduling and live connections are process-local; deploy a single backend replica.
- **Reports and operations:** project reports are persisted and exportable to PDF. Observability records workflows, agent/tool activity, validations, API errors, and LLM calls.

## Frontend

`frontend/src/app/` contains the authenticated shell, dashboard/project workspaces, MapLibre explorer, reserve and production views, workflow center, knowledge, memory, reports, observability, and settings. React Query manages server data; Zustand persists theme and the bearer token in browser localStorage. Vite builds static assets; Nginx provides history fallback and the API/WebSocket reverse proxy.

## Data model

The current SQLAlchemy metadata defines 24 tables: users, projects, project members, mining areas, datasets, geological formations, drill holes, geological samples, spatial layers, reserve assessments, production scenarios, workflow executions, agent tasks, tool executions, validation results, knowledge documents, document chunks, project memories, citations, reports, agent logs, audit logs, LLM calls, and API error events. Alembic migrations are in `backend/alembic/versions/`.

PostgreSQL/PostGIS is the production database image. SQLite is the local development database. Uploaded originals and normalized artifacts are written to volume-backed directories; dataset and document files must be retained with database backups.

## API surface

REST routes are versioned under `/api/v1/`. Interactive OpenAPI documentation is exposed by FastAPI at `/docs` and `/openapi.json` on the backend port. See [API_REFERENCE.md](API_REFERENCE.md) for the verified REST and WebSocket inventory.

## Security boundaries and operational limits

- Production startup rejects short, placeholder, or identical `SECRET_KEY` and `JWT_SECRET_KEY` values. Compose secrets are injected from the root `.env`; keep that file out of source control.
- The web client stores JWTs in localStorage. A successful logout clears the browser token; access tokens remain valid until expiry because server-side token revocation is not implemented. Nginx access logs omit query strings because workflow WebSocket authentication uses a query-string token. Use TLS, a strict content-security policy, careful script/dependency review, and short-lived production sessions; see [SECURITY_REVIEW.md](SECURITY_REVIEW.md).
- Registration is self-service and there is no built-in rate limiting. Put a trusted TLS reverse proxy and rate controls in front of a public deployment; restrict host access and monitor logs.
- Production resource results are scenarios based on explicit assumptions, not certified reserves. LLM output is labeled interpretation and does not replace deterministic tools or source evidence.
- Raster support, OCR, transformer semantic embeddings, distributed job scheduling, multi-replica WebSocket fanout, and account/session administration are not implemented.
