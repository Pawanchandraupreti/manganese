# Stage 14 — Knowledge Base, Memory, and Reports UI

## Delivered

- Added a project Knowledge Base workspace with authenticated document upload, processing/index status, page and passage counts, original-file download, metadata inspection, and deletion controls that surface backend citation restrictions.
- Added document search through the persisted retrieval endpoint. Results show source document, page, passage, match score, retrieval method, metadata, and passage/document IDs for citation inspection.
- Expanded Project Memory into a newest-first timeline with category filtering, source entry, source/agent/record ID inspection, and the existing create/edit/delete operations. Read-only project members can browse without mutation controls.
- Added a Reports workspace with project report generation, historical report selection, a structured snapshot preview, source citation inspection, full JSON snapshot inspection, authenticated PDF download, and report deletion. Report content and PDF are read from the existing persisted report API.
- Added authenticated Blob download helpers for the source-document and report PDF endpoints.

## Verification

- Frontend `npm run build` passed (TypeScript and Vite production build). Vite still reports the large MapLibre explorer chunk warning.
- Full backend suite passed: `51 passed`, with two third-party deprecation warnings. This covers the existing knowledge parsing/search/document APIs, memory APIs, and report generation/PDF APIs used by the new workspace.
- No dependencies changed; npm audit was not rerun (Stage 11 audit reported zero vulnerabilities).

## Limits

- Document search uses the current deterministic local feature-hash cosine retrieval implementation; it is not transformer-based semantic retrieval.
- Report previews display the persisted report snapshot. Regenerating a report creates another historical snapshot rather than modifying an earlier report.
- A document with saved workflow citations, or one still being indexed, may not be deleted; the backend remains authoritative and its error is shown in the UI.
