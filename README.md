# Manganese Intelligence

Manganese Intelligence is a project-based workspace for geological evidence, geospatial data, deterministic reserve scenarios, production planning, document search, agent workflows, and operational reports. Calculated values are kept distinct from user assumptions and optional LLM interpretations.

## Current status

Stages 1–17 are implemented and locally verified. The platform includes a FastAPI service, React/TypeScript client, PostgreSQL-backed Compose deployment, project-scoped evidence and memory, five specialized workflow agents, deterministic calculation tools, PDF reports, and project observability. See [Stage 16 QA](STAGE16_INTEGRATION_QA.md) and the [Stage 17 final report](STAGE17_DEPLOYMENT_FINAL_POLISH.md) for verification and known limits.

Key limits: reserve results are unclassified scenarios, not certified mineral resources or reserves; spatial datasets currently support vector and tabular formats, not raster; knowledge search uses local deterministic feature-hash vectors rather than transformer embeddings; the workflow scheduler and WebSocket connections run in one backend process, so run one backend replica; browser JWTs are stored in localStorage; logout discards the client token but does not revoke it server-side.

## Start with Docker Compose

Docker Desktop or Docker Engine with Compose is required. The Compose stack runs the production-mode backend, PostgreSQL with PostGIS, and Nginx-served frontend. The default host bindings are loopback-only: UI `http://localhost:8080`, backend/API docs `http://localhost:8000/docs`. PostgreSQL is available only on the internal Compose network.

1. Copy `.env.example` to `.env` in the repository root.
2. Replace `SECRET_KEY`, `JWT_SECRET_KEY`, and `POSTGRES_PASSWORD` with distinct random values. For example, run this command three times and use one output per variable:

   ```powershell
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

3. Start the stack:

   ```powershell
   docker compose up --build -d
   docker compose ps
   Invoke-RestMethod http://localhost:8080/api/v1/health
   ```

   Wait for the backend to become healthy. The first start applies Alembic migrations. The health response should be `{"status":"ok","database":"ok"}`.

4. Open `http://localhost:8080`, create an account, and create a project. The API reference is at `http://localhost:8000/docs` on the host running Compose.

Useful commands:

```powershell
docker compose logs -f backend
docker compose down             # stops containers and preserves database/uploads
docker compose up --build -d     # rebuilds and starts after updates
```

Do not use `docker compose down -v` for routine shutdown; it deletes the persistent database and upload volumes. See [Deployment and operations](DEPLOYMENT.md) for backups, environment configuration, and internet-facing deployment guidance.

## Deploy on Render

The repository includes [`render.yaml`](render.yaml), which provisions a public frontend, a private API service, and managed PostgreSQL in Singapore. The API uses a persistent disk for uploaded files and local vector data; the database URL from Render is adapted to the app's async PostgreSQL driver. The frontend proxies API and WebSocket traffic privately, so browsers use one HTTPS origin.

1. Push this repository to a Git provider supported by Render (usually GitHub). Do not commit `.env` or production secrets.
2. In Render, choose **New → Blueprint**, connect the repository, and select the branch containing `render.yaml`.
3. Review the resources and prices before applying. This configuration uses paid compute for the private API and a paid Postgres plan so uploads and database records persist. The public frontend uses Render's free web plan and can sleep when idle.
4. Apply the Blueprint. Render generates separate authentication secrets and deploys the frontend, API, and database. `LLM_PROVIDER=demo` works without a model API key; add `LLM_API_KEY` and configure the provider in the API service only if you want live model calls.
5. Wait for the `manganese-web` deployment to become live, open its `onrender.com` URL, register your account, and confirm the Systems status is operational. The frontend health check calls `/api/v1/health` through the private API.

The free frontend can take about a minute to wake after 15 minutes without traffic. The app currently uses a single API instance because workflow scheduling and WebSocket state are process-local. Render's persistent disk prevents horizontal scaling and brief downtime during API redeploys. See [Render deployment details](DEPLOYMENT.md#render-deployment) before using it for important data.

## Local development

Backend (PowerShell):

```powershell
cd backend
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The development backend creates the SQLite schema on startup. In a second terminal, start the frontend:

```powershell
cd frontend
npm ci
npm run dev
```

Open the Vite URL printed in the terminal (normally `http://localhost:5173`). Vite proxies API and WebSocket traffic to `http://127.0.0.1:8000`; set `VITE_DEV_API_ORIGIN` to change that backend address. The API docs are at `http://localhost:8000/docs`.

## Try the synthetic demo

After creating a user and project:

1. In the project’s **Datasets** view, upload [demo_drill_assays.geojson](examples/demo_drill_assays.geojson). It contains five synthetic points and assay-like properties around coordinate `[0, 0]`; none represents a real mine or survey.
2. Open the project’s **Workflows** view and start a Reserve evidence task. Use the `input_data` object from [demo_workflow.json](examples/demo_workflow.json). The task computes deterministic grade statistics and produces its validation checkpoint. Demo LLM mode returns an explicit “not configured” message and does not invent geological findings.
3. Inspect task output, tool inputs/outputs, and validation in the workflow trace.

The demo workflow receives its assay list explicitly; the current workflow engine does not automatically turn an uploaded dataset into agent input. See [User guide](USER_GUIDE.md) for the UI walkthrough.

## Documentation

- [Architecture](ARCHITECTURE.md)
- [API reference and route inventory](API_REFERENCE.md)
- [Deployment and operations](DEPLOYMENT.md)
- [Security review](SECURITY_REVIEW.md)
- [Stage 17 final report](STAGE17_DEPLOYMENT_FINAL_POLISH.md)
- [User guide](USER_GUIDE.md)
- [Data ingestion formats and limits](DATA_INGESTION.md)
- [Analytical tools and formulas](ANALYTICAL_TOOLS.md)
- [Agents](AGENT_ARCHITECTURE.md) and [workflow engine](WORKFLOW_ENGINE.md)
- [Knowledge and project memory](KNOWLEDGE_MEMORY.md)
- [Stage reports](STAGE7_APIS_REPORTING_OBSERVABILITY.md) through [Stage 16 QA](STAGE16_INTEGRATION_QA.md)

## Verification

From `backend/`, run `python -m pytest -q`. From `frontend/`, run `npm run build` and `npm audit --audit-level=moderate`. Docker verification: `docker compose config -q`, `docker compose build`, then `docker compose up -d` and check `/api/v1/health` through the frontend. Final Stage 17 checks passed **55 backend tests**, frontend build, npm audit (zero vulnerabilities), both app image builds, Nginx config test, Compose runtime health, synthetic dataset upload, and a deterministic demo workflow. See [Stage 17 final report](STAGE17_DEPLOYMENT_FINAL_POLISH.md).
