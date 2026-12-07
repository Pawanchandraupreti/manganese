# COMPREHENSIVE HANDOVER REPORT
### Project: Manganese Reserve Intelligence and Production Planning Platform

> **Status note:** The “Current verified state” section below is current as of 2026-11-28. The detailed inventory and planning sections later in this handover were written before implementation and are historical unless explicitly updated there. See the README, `ANALYTICAL_TOOLS.md`, `AGENT_ARCHITECTURE.md`, `KNOWLEDGE_MEMORY.md`, and `STAGE7_APIS_REPORTING_OBSERVABILITY.md` for current implementation summaries.

### Current verified state (2026-11-28)

- FastAPI starts through Uvicorn, mounts the authentication router, applies configured CORS, and provides `GET /api/v1/health` with a database query.
- The ORM and database now share one declarative base. Reserved SQLAlchemy `metadata` attributes are mapped as `extra_metadata` while retaining the existing `metadata` column names. The schema has 24 tables.
- Foreign keys and ORM relationships are present. No delete cascades or explicit lookup indexes are configured yet; parent deletion should be treated as restricted until domain lifecycle rules and indexes are added.
- Stage 2 adds 20 registered deterministic tools for geospatial validation/transformation/analysis, grade and resource equations, and production capacity/scheduling/scenario calculations. Every result carries formulas, units, input values, assumptions, duration, and status. See `ANALYTICAL_TOOLS.md`.
- Stage 3 adds structured geospatial, reserve evidence, production planning, validation/risk, and orchestration agents. Domain agents call only allowlisted tools, track execution and provenance, and may return a separate labeled interpretation when a real LLM provider is configured. Demo mode produces no geological or production findings. The orchestrator runs independent tasks concurrently, supports an explicit reserve-to-production dependency, validates tool results, and includes domain warnings. See `AGENT_ARCHITECTURE.md`.
- Stage 4 adds persistent DAG definitions and task state, bounded concurrent scheduling, dependency references, retry/timeout handling, cancellation, restart recovery, approval checkpoints, task and tool logs, validation checkpoints, authenticated workflow history/status controls, and WebSocket snapshot/progress streaming. See `WORKFLOW_ENGINE.md`.
- Stage 5 adds authenticated project CRUD and summaries, guarded project deletion, dataset upload/processing/query APIs, mining-area and spatial-layer CRUD, drill-hole/sample CRUD, and a geospatial analysis endpoint. Supported ingestion formats are GeoJSON, CSV, KML, Shapefile ZIP, XLSX, and XLSM; originals are retained and successful parsing creates normalized output. Raster formats are rejected until a raster processing stack is added. See `DATA_INGESTION.md`.
- Stage 6 adds authenticated PDF, DOCX, TXT, CSV, and Markdown document ingestion, extraction, chunking, deterministic persisted feature-hash embeddings, citation-grounded retrieval, memory CRUD/search, project isolation, and automatic relevant-memory context in workflow agent runs. See `KNOWLEDGE_MEMORY.md`.
- Stage 6 verification: 47 backend tests passed across Stages 1–6 after adding parser, RAG, memory, agent-context, recovery, and Alembic migration checks. `compileall` succeeded and `pip check` found no broken requirements. PyPDF2 and ReportLab emit advisory deprecation warnings; tests pass.
- Stage 7 adds persisted deterministic production scenarios, evidence-based project reports with PDF export, project and admin observability APIs, provider token-usage telemetry, and API error events. See `STAGE7_APIS_REPORTING_OBSERVABILITY.md`.
- Stage 7 verification: 49 backend tests passed across Stages 1–7, including scenario CRUD/calculation, report content and PDF export, observability records, API error middleware, LLM usage recording, and Alembic migration checks. `compileall` succeeded and `pip check` found no broken requirements.
- SQLite schema creation is enabled for development. Alembic has an explicit initial migration and is configured for async SQLite or PostgreSQL URLs. The backend container runs migrations before Uvicorn.
- Authentication uses configured JWT secrets and expiration, password hashing, current-user and admin dependencies, and protected logout. Production startup rejects missing, placeholder, short, or duplicated application and JWT secrets.
- Foundation tests cover health, registration, login, profile access, logout, invalid credentials/tokens, duplicates, and invalid payloads.
- The project has workflow, Stage 5 domain lifecycle, Stage 6 knowledge/memory, and Stage 7 production/report/observability APIs. The frontend application remains unimplemented. The Docker Compose frontend image is therefore not buildable yet.
- Verification result: 43 backend tests passed across Stages 1–5, including parser safety, startup recovery for interrupted dataset processing, upload validation, authenticated domain API round trips, and persisted data retrieval. `compileall` succeeded and `pip check` found no broken requirements. Development startup upgrades existing SQLite databases with the workflow retry counter; the equivalent Alembic revision is `7c9f4a2b1d10`. Stage 1/2 previously passed the health endpoint check and an isolated Alembic upgrade/downgrade/re-upgrade. Docker could not be built because the Docker Desktop daemon was unavailable.
- Verification environment caveat: the available interpreter is Python 3.13, while the declared backend dependency set targets Python 3.11 and includes releases without Python 3.13 wheels. Tests ran in an ignored virtual environment with newer compatible Pydantic, SQLAlchemy, and aiosqlite versions; run them on Python 3.11 to verify the exact pinned dependency set.
**Repository Working Directory:** `c:\Users\Pawan Chandra Upreti\manganese`
**Timestamp of Handover:** 2026-11-28

---

### 1. Project Overview and Architecture

The platform **Manganese Intelligence** is an enterprise agentic AI platform designed for manganese mining reserve evaluation, geospatial spatial analysis, geological evidence verification, and deterministic production planning.

#### Architectural Principles:
1. **Separation of Evidence Classes:** Explicitly distinguishes *Input Data*, *Calculated Outputs*, *Retrieved Evidence*, *Model Predictions*, *AI Interpretations*, and *User Assumptions*.
2. **Deterministic Computation First:** Quantitative parameters (mine life, ore volume, contained manganese, recoverable grade, throughput constraints) are executed by deterministic numerical tools, not hallucinated in LLM generation tokens.
3. **Multi-Agent Directed Acyclic Graph (DAG):** Five specialized agents (`GeospatialAgent`, `ReserveEvidenceAgent`, `ProductionPlanningAgent`, `ValidationAgent`, and `OrchestratorAgent`) coordinate through a structured dependency workflow graph.
4. **Resilient LLM Abstraction:** A provider-agnostic layer connects to Gemini, OpenAI, or Anthropic, with an offline deterministic fallback mode for local demonstration without active API keys.

---

### 2. Technologies and Dependencies Used

* **Backend Framework:** Python 3.11, FastAPI (`fastapi==0.104.1`), Uvicorn (`uvicorn==0.24.0`), Pydantic v2 (`pydantic==2.5.2`, `pydantic-settings==2.1.0`).
* **Database & ORM:** SQLAlchemy 2.0 (`sqlalchemy==2.0.23`), `aiosqlite==0.19.0` (async SQLite for development), PostGIS/PostgreSQL 16 driver ready.
* **Authentication:** PyJWT (`PyJWT==2.8.0`), Passlib + bcrypt (`passlib[bcrypt]==1.7.4`, `bcrypt==4.1.2`).
* **Document Intelligence:** PyPDF2 (`PyPDF2==3.0.1`) and python-docx (`python-docx==1.1.0`) extract document text; current feature-hash vectors persist in SQL. ChromaDB (`chromadb==0.4.18`) is declared but not integrated.
* **Reporting:** ReportLab (`reportlab==4.0.8`), orjson (`orjson==3.9.10`), aiofiles (`aiofiles==23.2.1`).
* **Containerization & Deployment:** Docker, Docker Compose, Nginx Alpine, PostGIS (`postgis/postgis:16-3.4-alpine`).
* **Frontend Target Stack (Planned):** Node.js 20, React 18, TypeScript, Vite, Tailwind CSS, MapLibre GL JS, Recharts, Zustand, Lucide React, Axios.

---

### 3. Complete Folder and File Structure

Below is the verified file tree of the repository:

```
c:\Users\Pawan Chandra Upreti\manganese\
├── .env.example                               # Global env template (1,036 B)
├── .gitignore                                 # Git ignore patterns (370 B)
├── ARCHITECTURE.md                            # Comprehensive system architecture (9,786 B)
├── docker-compose.yml                         # Multi-container orchestration (1,414 B)
├── Makefile                                   # Automation targets (489 B)
├── README.md                                  # Complete product documentation (14,966 B)
├── HANDOVER_REPORT.md                         # This comprehensive handover file
├── backend/
│   ├── .env.example                           # Backend-specific env defaults (449 B)
│   ├── Dockerfile                             # Python 3.11 container definition (442 B)
│   ├── requirements.txt                       # Python dependencies (480 B)
│   ├── uploads/                               # Upload staging directory (created)
│   └── app/
│       ├── __init__.py                        # Package marker (50 B)
│       ├── config.py                          # Pydantic Settings configuration (1,054 B)
│       ├── database.py                        # Async SQLAlchemy engine & session (1,048 B)
│       ├── agents/
│       │   ├── __init__.py                    # Agent exports (778 B)
│       │   └── llm.py                         # Multi-provider LLM abstraction (8,076 B)
│       ├── auth/
│       │   ├── __init__.py                    # Auth marker (30 B)
│       │   ├── dependencies.py                # Security dependencies & JWT extractors (2,256 B)
│       │   ├── router.py                      # /api/v1/auth endpoints (1,650 B)
│       │   ├── schemas.py                     # Auth Pydantic request/response schemas (850 B)
│       │   └── service.py                     # Auth service & password hashing (3,225 B)
│       └── models/
│           ├── __init__.py                    # Model exports (931 B)
│           └── models.py                      # Complete 21-table ORM schema (22,742 B, 425 lines)
└── frontend/
    ├── Dockerfile                             # Multi-stage Node builder & Nginx runner (300 B)
    └── nginx.conf                             # Nginx reverse proxy configuration (642 B)
```

---

### 4. Features Implemented So Far

1. **System & Security Architecture Blueprint:** Detailed specification in `ARCHITECTURE.md` establishing contracts, tool definitions, and the 5-agent DAG.
2. **Container Infrastructure:** Functional `docker-compose.yml`, multi-stage `frontend/Dockerfile`, and `backend/Dockerfile` configured with PostGIS and volume mounts.
3. **Enterprise Database ORM (`backend/app/models/models.py`):** 21 relational tables mapped using SQLAlchemy 2.0 Mapped syntax with UUID keys, foreign key constraints, JSON serialization, and timestamps.
4. **Full Authentication Engine (`backend/app/auth/`):** Password hashing with bcrypt, JWT token issuing and decoding, and user authentication dependencies.
5. **LLM Provider Abstraction (`backend/app/agents/llm.py`):** Universal client supporting OpenAI, Google Gemini, Anthropic Claude, and deterministic JSON demonstration fallback templates for geospatial, reserve, production, and validation outputs.

---

### 5. Features That Are Fully Functional

* **JWT Authentication Logic:** `authenticate_user`, `register_user`, `create_access_token`, `verify_token` are fully implemented in `app/auth/service.py`.
* **Database Engine & Session Management:** `app/database.py` handles asynchronous sessions (`AsyncSession`), connection pooling, and declarative base loading.
* **LLM Provider Dispatcher:** `LLMProvider` in `app/agents/llm.py` can generate completions or supply deterministic mock templates for local evaluation without external API calls.
* **Database Models:** All entity mappings in `app/models/models.py` are syntactically and structurally complete.

---

### 6. Features That Are Partially Implemented

* **Agent System Package (`app/agents/`):** `llm.py` and `__init__.py` exist, but `__init__.py` references `base.py`, `orchestrator.py`, `geospatial_agent.py`, `reserve_agent.py`, `production_agent.py`, and `validation_agent.py`, which are not yet written on disk.
* **Auth Subsystem:** The router and service exist, but the FastAPI main application file (`backend/app/main.py`) has not yet been created to mount `auth.router`.

---

### 7. Historical Pre-Implementation Plan (Superseded)

The implementation task list in this section was written before Stages 1–6 and is retained as historical context. Use the current verified state at the top of this report for implementation status.

1. **FastAPI Main Application (`backend/app/main.py`):** App initialization, CORS configuration, exception handling, and router registration.
2. **Agent Implementations & Tools:**
   - `app/agents/base.py`, `orchestrator.py`, `geospatial_agent.py`, `reserve_agent.py`, `production_agent.py`, `validation_agent.py`.
   - Tool modules: `geospatial_tools.py`, `reserve_tools.py`, `production_tools.py`, `knowledge_tools.py`, `reporting_tools.py`.
3. **Workflow DAG Engine:** `app/agents/workflow/engine.py`, `state.py`, `models.py`, and `websocket.py`.
4. **Domain REST Endpoints:**
   - `app/projects/` (CRUD, dashboard summary).
   - `app/datasets/` (file upload handler, parsers for GeoJSON/CSV/KML).
   - `app/geospatial/` (layer query, boundary metrics).
   - `app/reserves/` (drill hole queries, interactive resource recalculation).
   - `app/production/` (scenario calculation, sensitivity comparisons).
   - `app/knowledge/` (document ingestion, chunking, citation-grounded feature-hash retrieval; see Stage 6 status).
   - `app/memory/` (project-level memory CRUD).
   - `app/reports/` (report compilation, PDF generation).
   - `app/observability/` (audit logging, task timing, tool trace explorer).
5. **Synthetic Demonstration Dataset Seeder (`app/demo/seed.py`):** Central India / Nagpur manganese deposit synthetic data generation.
6. **Frontend Single Page Application (`frontend/`):** React Vite scaffolding, MapLibre GL map, charts, and all 11 user-facing views.

---

### 8. Current Frontend Status

* **Status:** Scaffolded container infrastructure only (`frontend/Dockerfile`, `frontend/nginx.conf`).
* **Existing Code:** No React code, `package.json`, or Vite configurations exist on disk yet.
* **Remaining Work:** Initialize Vite React TypeScript project, configure Tailwind CSS, install UI dependencies (`maplibre-gl`, `recharts`, `lucide-react`, `zustand`, `@tanstack/react-query`), and implement the 11 pages outlined in Section 15 of the specification.

---

### 9. Current Backend Status

* **Status:** Foundational setup complete; domain business logic and router mounting pending.
* **Existing Code:** Database models, database connection, configuration, authentication, and LLM abstraction.
* **Remaining Work:** Write `backend/app/main.py`, the agent classes, analytical calculation tools, workflow DAG engine, domain routers, and the demo seed script.

---

### 10. Agent Architecture and Which Agents Actually Work

#### Architecture Plan:
* `BaseAgent`: Defines common structure, tool binding, execution timers, and error catching.
* `GeospatialAgent`: Analyzes boundaries, formations, spatial clustering of drill holes, and GIS GeoJSON layers.
* `ReserveEvidenceAgent`: Evaluates drill hole assays, classifies deposits (occurrence vs. inferred/indicated resource), and calculates volumes.
* `ProductionPlanningAgent`: Schedules annual extraction, equipment bottlenecks, and capacity scenarios.
* `ValidationAgent`: Cross-verifies calculations, checks unit consistency, detects hallucinations, and flags unverified claims.
* `OrchestratorAgent`: Central coordinator delegating tasks according to a dependency DAG and synthesizing final reports.

#### Current Functional Status:
* **No agents are executable right now** because the agent class files (`base.py`, `geospatial_agent.py`, etc.) have not yet been written.
* The LLM provider that will power their natural language reasoning (`app/agents/llm.py`) is fully functional.

---

### 11. AI Model / Provider Configuration

Configured inside `app/config.py` and `app/agents/llm.py`:
* **Environment Variables:**
  - `LLM_PROVIDER`: `"demo"` (default fallback), `"openai"`, `"google"`, or `"anthropic"`.
  - `LLM_API_KEY`: API key string (optional in demo mode).
  - `LLM_MODEL`: Target model (e.g., `gemini-1.5-pro`, `gpt-4`, `claude-3-5-sonnet`).
* **Deterministic Fallback Behavior:** When `LLM_PROVIDER="demo"` or if no API key is supplied, `LLMProvider.generate()` returns pre-structured JSON responses for geospatial, reserve, production, and validation queries.

---

### 12. Database Schema and Migration Status

* **Schema Location:** `backend/app/models/models.py` (425 lines).
* **Entities Implemented (21 tables):**
  1. `users`
  2. `projects`
  3. `project_members`
  4. `mining_areas`
  5. `datasets`
  6. `geological_formations`
  7. `drill_holes`
  8. `geological_samples`
  9. `spatial_layers`
  10. `reserve_assessments`
  11. `production_scenarios`
  12. `workflow_executions`
  13. `agent_tasks`
  14. `tool_executions`
  15. `validation_results`
  16. `knowledge_documents`
  17. `document_chunks`
  18. `project_memories`
  19. `citations`
  20. `reports`
  21. `agent_logs` & `audit_logs`
* **Migration Status:** No Alembic migrations have been generated yet. The project is designed to use SQLAlchemy's `Base.metadata.create_all` during startup in development mode.

---

### 13. API Endpoints Implemented

Only Auth endpoints are written in code (`backend/app/auth/router.py`), though not yet mounted in `main.py`:
* `POST /api/v1/auth/register` — User registration.
* `POST /api/v1/auth/login` — Authentication & JWT issuing.
* `POST /api/v1/auth/logout` — Logout handler.
* `GET /api/v1/auth/me` — Authenticated user profile.

All other domain routers (`/projects`, `/datasets`, `/geospatial`, `/reserves`, `/production`, `/knowledge`, `/memory`, `/reports`, `/observability`, `/workflows`) are pending.

---

### 14. Authentication Status

* **Status:** Fully coded in `app/auth/` using JWT Bearer tokens and bcrypt password hashing.
* **Default Demo Accounts Planned:**
  - Admin: `admin@manganese.ai` / `admin123456`
  - Demo User: `demo@manganese.ai` / `demo123456`
* **Pending:** Connect `auth.router` to `main.py` and run tests against the live endpoint.

---

### 15. Geospatial Functionality

* **Status:** Database models (`MiningArea`, `SpatialLayer`, `GeologicalFormation`, `DrillHole`) are defined.
* **Pending:**
  - `geospatial_tools.py` implementing Haversine polygon area, bounding box computation, spatial clustering, and GeoJSON conversion.
  - MapLibre GL frontend workspace with dark-matter tiles, boundary polygons, and drill hole marker popups.

---

### 16. RAG and Document Processing Status

* **Implemented:** PDF, DOCX, TXT, CSV, and Markdown extraction; bounded overlapping chunks; persistent deterministic local feature-hash vectors; project-scoped citation-grounded retrieval; source metadata; original-file retention; processing status and recovery.
* **Limitation:** Current retrieval is lexical feature-hash cosine similarity, not model-based semantic search. Scanned PDFs without text require OCR, which is not implemented. ChromaDB is declared but is not integrated.
* **Routes and operational details:** `KNOWLEDGE_MEMORY.md`.

---

### 17. Persistent Memory Status

* **Implemented:** Authenticated project-isolated memory creation, reading, editing, deletion, category filtering, and relevance retrieval. Categories include objectives, findings, assumptions, decisions, risks, issues, scenarios, and geological observations.
* **Agent access:** Workflow agents retrieve relevant memory for their project; execution context is preserved in workflow task output and supplied separately to configured LLM interpretation.
* **Routes and operational details:** `KNOWLEDGE_MEMORY.md`.

---

### 18. Workflow Orchestration and Asynchronous Execution Status

* **Status:** Workflow execution models (`WorkflowExecution`, `AgentTask`, `ToolExecution`, `ValidationResult`) are defined.
* **Pending:**
  - Workflow DAG engine (`engine.py`) to resolve dependencies and run independent tasks asynchronously via `asyncio.gather`.
  - WebSocket manager (`websocket.py`) to stream real-time task progress to the frontend.

---

### 19. Testing Completed and Results

* Stage 7 verification completed: 49 backend tests passed across Stages 1–7, including production scenario lifecycle and calculation, project reports and PDF output, project/system observability, LLM usage recording, API-error persistence, and migration checks. `compileall` succeeded and `pip check` found no broken requirements.
* Verification environment uses Python 3.13 with compatible installed dependencies; the repository pins a Python 3.11-oriented set, so that exact dependency environment still needs a separate run.

---

### 20. Current Bugs, Errors, or Blockers

1. **Import Error in `backend/app/agents/__init__.py`:**
   - The file attempts to import `BaseAgent`, `GeospatialAgent`, `ReserveAgent`, `ProductionAgent`, `ValidationAgent`, and `OrchestratorAgent` from `app.agents.*`. These files do not exist yet. Any attempt to import `app.agents` will raise an `ImportError` until these files are created or the imports are commented out.
2. **Missing `main.py`:**
   - There is no application entrypoint to start Uvicorn yet.
3. **No Frontend Code:**
   - The frontend directory only contains Docker configuration files.

---

### 21. Commands Required to Run the Application

#### Backend (Development Mode):
```powershell
cd "c:\Users\Pawan Chandra Upreti\manganese\backend"
# 1. Create and activate virtual environment
python -m venv venv
.\venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run FastAPI application (once main.py is created)
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

#### Frontend (Development Mode):
```powershell
cd "c:\Users\Pawan Chandra Upreti\manganese\frontend"
# 1. Initialize & install (once Vite project is created)
npm install

# 2. Start Vite development server
npm run dev
```

#### Production (Docker):
```powershell
cd "c:\Users\Pawan Chandra Upreti\manganese"
docker-compose up --build
```

---

### 22. Environment Variables Required

Key variables defined in `.env.example`:
```env
APP_NAME=Manganese Intelligence
APP_ENV=development
DEBUG=true
SECRET_KEY=dev-secret-key-change-in-production-123456789
JWT_SECRET_KEY=jwt-secret-key-change-in-production-987654321
DATABASE_URL=sqlite+aiosqlite:///./data/manganese.db
LLM_PROVIDER=demo
CHROMA_PERSIST_DIR=./data/chroma
UPLOAD_DIR=./uploads
SEED_DEMO_DATA=true
```

---

### 23. Current Git Status and Recent Changes

* **Branch:** `master`
* **Commits:** No commits made yet.
* **Working Tree:** All created files are currently untracked:
  ```
  Untracked files:
    .env.example
    .gitignore
    ARCHITECTURE.md
    HANDOVER_REPORT.md
    Makefile
    README.md
    backend/
    docker-compose.yml
    frontend/
  ```

---

### 24. Exact Task Being Worked On When Stopped

Stages 12–17 are implemented and verified. Stage 17 deployment and final-polish results are recorded in `STAGE17_DEPLOYMENT_FINAL_POLISH.md`.

---

### 25. The Next 5 Highest-Priority Tasks for the Next Agent

No subsequent stage is active. Further product work requires a new user request.

### Current handover (2026-11-30)

Stages 12–17 are complete. See stage reports `STAGE12_PRODUCTION_PLANNING.md` through `STAGE17_DEPLOYMENT_FINAL_POLISH.md`. Final Stage 17 checks passed: `55` backend tests, frontend production build, npm audit with zero vulnerabilities, both Docker image builds, Nginx config validation, Compose startup/migrations, PostgreSQL registration and project creation, synthetic dataset upload, and the demo Reserve workflow. The PostgreSQL UTC datetime compatibility fix was verified against the running Compose stack. Temporary QA containers and volumes were removed. No subsequent stage is active.

- Stage 8 frontend foundation is implemented and verified: auth screens, session persistence and revalidation, protected workspace navigation, responsive shell, project and health API views, settings, theme, shared request/error handling, and Vite proxy. Clean `npm ci`, TypeScript plus Vite production build, and npm audit (zero vulnerabilities) passed. See `STAGE8_FRONTEND.md`.
- Stage 9 dashboard and project workspace is implemented and verified: live dashboard and project inventory, project CRUD controls, dataset upload/deletion, mining-area creation/deletion, drill-hole/sample inspection, workflow/tool history, report-backed reserve assessment snapshots, production scenario summaries, validation counts, activity, and project memory CRUD. The production build passed and 8 existing backend API tests passed. See `STAGE9_DASHBOARD_PROJECT_WORKSPACE.md` for API sources and limitations.
- Stage 10 geospatial explorer is implemented and verified: MapLibre overlays for persisted mining boundaries, spatial layers, located drill holes, and normalized GeoJSON datasets; map layer controls, popups, coordinate display, fit/reset/refresh controls, and persisted-input spatial analysis. Frontend build and npm audit passed; 14 existing geospatial/API tests passed. See `STAGE10_GEOSPATIAL_EXPLORER.md` for provider setup and limitations.
- Stage 11 reserve intelligence workspace is implemented and verified: persisted evidence summaries, grade and length-weighted calculations, deterministic low/base/high scenarios, sensitivity, formulas/units/assumptions, and saved unclassified assessment snapshots. Authenticated reserve-tool and assessment endpoints are covered by the full backend suite. Frontend production build passed; 50 backend tests passed; npm audit found zero vulnerabilities. See `STAGE11_RESERVE_INTELLIGENCE.md`.

