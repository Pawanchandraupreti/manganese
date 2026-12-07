# Stage 16 — Integration Testing and Quality Assurance

## Scope

Reviewed authentication and authorization, project and dataset APIs, geospatial and reserve calculations, production planning, knowledge retrieval and project memory, agents and workflow execution, reports, observability, frontend integration, and Docker deployment configuration.

## Verification

- Full backend suite: **53 passed**. Two dependency deprecation warnings remain (PyPDF2 and ReportLab's `ast.NameConstant` use).
- Python bytecode compilation (`python -m compileall -q app`): passed.
- Frontend production build (`npm run build`, including TypeScript): passed. Vite reports the existing large MapLibre chunk warning.
- Dependency audit (`npm audit --audit-level=moderate`): **0 vulnerabilities**.
- Docker Compose configuration (`docker compose config -q`): passed with required QA-only environment values.
- Docker Compose built both application images successfully after removing the unused GDAL development dependency from the backend image (raster processing is not implemented; all Python requirements installed from wheels).
- Compose runtime smoke check passed: PostgreSQL became healthy, all Alembic migrations completed, backend `/api/v1/health` returned HTTP 200 with database `ok`, and the frontend returned HTTP 200 for `/` and for the proxied `/api/v1/health` route. Temporary containers, network, and QA volumes were removed afterward.
- Added a regression test ensuring the Nginx `/api/` proxy forwards WebSocket upgrade headers for workflow WebSocket endpoints.

## Fixes and coverage

- Corrected Nginx proxy forwarding so workflow WebSockets under `/api/v1/.../ws` can upgrade successfully.
- Added `.dockerignore` files to keep local virtual environments, dependency trees, build output, databases, uploads, and tests out of production build contexts.
- Removed the backend Dockerfile's unused GDAL and compiler installation. Current geospatial dependencies install as binary wheels; raster processing remains outside the implemented feature set.
- Existing backend integration coverage exercises authentication, membership-protected project APIs, data ingestion, analytical calculations, persisted agent/workflow behavior, approval/history/cancel flows, report generation, and observability/settings APIs.

## Limits

- Browser-driven registration/login UI smoke tests were not performed. The computer-use policy disallows automating account creation and sign-in flows; the backend authentication and protected-route integration tests were run instead.
- Frontend QA is a TypeScript and production-build check; the repository has no configured browser E2E test runner.
- Knowledge retrieval uses deterministic local feature-hash vectors, and raster processing remains unimplemented (existing product limitations).
