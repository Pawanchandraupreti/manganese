# Stage 9 — Dashboard and project workspace

## Delivered

- Replaced the Stage 8 overview cards with a dashboard backed by persisted project APIs: project inventory, dataset processing states, workflow history, tool executions, validation counts, production scenarios, activity logs, and reserve assessments recorded in ready report snapshots.
- Added a project register with create flow and project inventory summaries.
- Added project workspaces with Overview, Datasets, Mining areas, Geological evidence, Analysis history, Project memory, and Settings sections.
- Added project create, edit, archive, and guarded delete flows. Project deletion errors from the API are shown to the user.
- Added dataset upload and deletion, mining-area GeoJSON creation and deletion, drill-hole/sample inspection, and project-memory create/edit/delete.
- Project controls respect membership roles: viewers cannot change project data; only owners see project deletion.
- Added responsive dashboard, register, tables, resource forms, project tabs, evidence lists, and memory cards.

## Verification

- `npm run build` passed after Stage 9 changes (TypeScript and Vite production bundle).
- Existing backend API coverage passed: `test_domain_apis.py`, `test_stage7_apis.py`, and `test_knowledge_memory.py` — 8 passed. Tests were run outside the sandbox because Windows asyncio TestClient setup requires a local socketpair.
- Stage 8's clean `npm ci` and `npm audit --audit-level=moderate` remain valid for the unchanged dependency lockfile; audit reported zero vulnerabilities.
- Frontend API paths and request bodies were checked against the existing FastAPI route and Pydantic schema implementations.

## Known limits

- Dashboard activity panels aggregate the eight most recently updated projects; the project register still lists all accessible projects.
- Reserve assessments are read from the latest ready project report snapshot because the backend has no dedicated reserve-assessment listing endpoint. Snapshot values are labeled with their report timestamp.
- Mining-area creation accepts GeoJSON pasted into the form. Map editing belongs to Stage 10.
- Drill-hole and assay evidence is currently inspectable but not edited from this workspace.
