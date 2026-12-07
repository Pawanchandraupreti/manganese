# Stage 15 — Observability and Settings

## Delivered

- Added a project Observability workspace backed by persisted API records. It displays workflow status/history, agent task activity and retries, tool calls with inputs/outputs, agent logs, API error events, validation checkpoints, performance durations, and per-project LLM provider/model usage with status, latency, and token counts.
- Added project-scoped endpoints for validation history and API error history. Existing project observability endpoints provide workflows, agents, tools, logs, summary metrics, and LLM calls; all routes enforce project membership.
- Expanded Settings with profile display-name editing, local theme preference, links to project configuration, account/session security status, environment/database health, upload limits, and LLM provider configuration status.
- Added an authenticated runtime configuration endpoint that returns provider/model and a boolean key-configured signal, but never returns API keys, secret values, database URLs, or connection strings. LLM configuration remains deployment-environment managed.
- Added `PATCH /api/v1/auth/me` for the authenticated user's display name. Email, role, password, and tokens are not modified by this action.

## Verification

- Frontend `npm run build` passed (TypeScript and Vite production build). Vite continues to report the large MapLibre explorer chunk warning.
- Focused Stage 15 and reporting tests passed (`3 passed`).
- Full backend suite passed: `52 passed`, with two third-party deprecation warnings.
- No dependencies changed; npm audit was not rerun (Stage 11 audit reported zero vulnerabilities).

## Limits

- LLM provider and model are read-only in the UI because configuration is deployment-environment managed. The interface shows whether a key is configured without exposing its value.
- Session policy and database/provider status are informative. Password changes, session revocation, and database administration are outside the current settings APIs.
- Observability views are project-scoped and show the latest records allowed by the API's page-size limits; system-wide observability remains admin-only.
