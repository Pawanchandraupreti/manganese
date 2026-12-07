# Stage 17 — Deployment, Documentation, and Final Polish

## Delivered

- Hardened Docker Compose defaults: frontend and backend host bindings are loopback-only, PostgreSQL is internal-only, optional LLM settings are passed only to the backend, frontend startup waits for backend health, and the production backend uses `DEBUG=false` and Alembic migrations.
- Added the root Compose `.env.example` with required secrets and configurable host ports. Production values must be distinct generated secrets; placeholders are rejected by application startup.
- Added UTC-aware SQLAlchemy datetime adaptation for the existing naive timestamp schema. UTC instants are stored as naive UTC database values and restored as aware UTC values on reads, preserving SQLite/PostgreSQL and existing-schema compatibility without a migration.
- Updated README and architecture docs. Added deployment/operations, API route inventory, user guide, and security review documents.
- Added explicitly synthetic GeoJSON assay data and a matching example Reserve evidence workflow.
- Updated Nginx access logs to omit query parameters, preventing the browser WebSocket token query from appearing in access logs. Added regression coverage for WebSocket upgrade headers and query-token log redaction.

## Verification

- Backend suite: **55 passed**, with two third-party deprecation warnings (PyPDF2 and ReportLab `ast.NameConstant`).
- Frontend TypeScript/Vite production build: passed; existing MapLibre chunk-size warning remains.
- `npm audit --audit-level=moderate`: **0 vulnerabilities**.
- Compose configuration validation and builds of both application images: passed.
- Nginx `nginx -t`: passed.
- Compose runtime: PostgreSQL became healthy, Alembic migrations completed, backend health was healthy, and frontend root and proxied API health returned HTTP 200. The default host port 8080 was unavailable on this Windows host, so runtime verification used configurable loopback port 18080.
- PostgreSQL end-to-end flow: registration, login, project creation, synthetic GeoJSON upload/normalization (5 features), and the demo Reserve evidence workflow all passed. The workflow completed with deterministic mean grade **28.3% Mn**.
- Query-token log-redaction smoke check: a sentinel query value was absent from frontend access logs.
- QA containers, network, and temporary database/upload volumes are removed after verification.

## Security and operational limits

- Compose is a single-host starter deployment, not a complete public-cloud production platform. Internet-facing hosts still need TLS termination, perimeter rate limits, secure headers/CSP, secret management, monitoring, and tested backups.
- The backend workflow scheduler and WebSocket connections are process-local; deploy a single backend replica.
- Browser JWTs are stored in localStorage. Logout clears the browser copy, but server-side revocation, MFA, email verification, and account recovery are not implemented.
- Raster ingestion, OCR, transformer embeddings, and distributed workflow scheduling remain unimplemented. Reserve estimates are unclassified scenarios, not certified resources/reserves.
- The demo uploads and workflow are separate inputs: uploaded project datasets are not automatically bound into agent workflow inputs.

## Final project status

Stages 1–17 are complete. Deployment, test results, API inventory, user instructions, architecture, limitations, and security notes are documented in the repository README and linked references. No subsequent stage is active.
