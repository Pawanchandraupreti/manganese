"""FastAPI application entry point."""

from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.auth.router import router as auth_router
from app.analytical_tools.router import router as analytical_tools_router
from app.agents.workflow.router import router as workflow_router, workflow_engine
from app.datasets.router import dataset_processing_manager, router as datasets_router
from app.geospatial.router import router as geospatial_router
from app.knowledge.router import knowledge_processing_manager, router as knowledge_router
from app.memory.router import router as memory_router
from app.observability.router import router as observability_router
from app.projects.router import router as projects_router
from app.production.router import router as production_router
from app.reports.router import router as reports_router
from app.reserves.router import assessment_router as reserve_assessments_router, router as evidence_router
from app.settings.router import router as settings_router
from app.config import settings
from app.database import async_session, check_db, engine, init_db
from app.models.models import ApiErrorEvent


logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("manganese")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize the local schema and release database connections."""
    if settings.app_env.lower() == "production":
        configured_secrets = (settings.secret_key, settings.jwt_secret_key)
        if any(
            not secret
            or len(secret) < 32
            or secret.startswith("replace-with-")
            for secret in configured_secrets
        ):
            raise RuntimeError("Production requires distinct, non-placeholder secrets of at least 32 characters")
        if settings.secret_key == settings.jwt_secret_key:
            raise RuntimeError("SECRET_KEY and JWT_SECRET_KEY must be different in production")
    if settings.app_env == "development":
        await init_db()
    await dataset_processing_manager.resume_processing()
    await knowledge_processing_manager.resume_processing()
    await workflow_engine.resume_incomplete()
    yield
    await dataset_processing_manager.shutdown()
    await knowledge_processing_manager.shutdown()
    await workflow_engine.shutdown()
    await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    description="Geospatial and mining analytics platform",
    version="1.0.0",
    debug=settings.debug,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def record_api_error_events(request: Request, call_next):
    try:
        response = await call_next(request)
    except Exception:
        await _persist_api_error(request, 500)
        raise
    if response.status_code >= 400:
        await _persist_api_error(request, response.status_code)
    return response


async def _persist_api_error(request: Request, status_code: int) -> None:
    if request.url.path.startswith("/api/v1/"):
        parts = request.url.path.strip("/").split("/")
        project_id = parts[3] if len(parts) > 3 and parts[:3] == ["api", "v1", "projects"] else None
        try:
            async with async_session() as db:
                db.add(ApiErrorEvent(
                    user_id=getattr(request.state, "user_id", None),
                    project_id=project_id,
                    method=request.method[:10],
                    path=request.url.path[:500],
                    status_code=status_code,
                ))
                await db.commit()
        except Exception:
            logger.exception("Could not persist API error telemetry for %s %s",
                             request.method, request.url.path)


@app.exception_handler(SQLAlchemyError)
async def database_exception_handler(request: Request, exc: SQLAlchemyError):
    logger.exception("Database request failed: %s %s", request.method, request.url.path)
    return JSONResponse(status_code=503, content={"detail": "Database operation failed"})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled request error: %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.include_router(auth_router)
app.include_router(analytical_tools_router)
app.include_router(projects_router)
app.include_router(datasets_router)
app.include_router(geospatial_router)
app.include_router(evidence_router)
app.include_router(reserve_assessments_router)
app.include_router(knowledge_router)
app.include_router(memory_router)
app.include_router(production_router)
app.include_router(reports_router)
app.include_router(observability_router)
app.include_router(settings_router)
app.include_router(workflow_router)


@app.get("/api/v1/health", tags=["health"])
async def health():
    """Readiness check: confirms the application can query its database."""
    await check_db()
    return {"status": "ok", "database": "ok"}


# Render's free deployment bundles the SPA with the API so both use one origin
# and no private service or disk is required. Local Compose continues to use
# its separate Nginx frontend because this directory is absent there.
frontend_dist = Path(os.getenv("FRONTEND_DIST_DIR", "/app/frontend_dist")).resolve()
if frontend_dist.is_dir():
    frontend_assets = frontend_dist / "assets"
    if frontend_assets.is_dir():
        from fastapi.staticfiles import StaticFiles

        app.mount("/assets", StaticFiles(directory=frontend_assets), name="frontend-assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def frontend_fallback(path: str):
        """Serve static public files and route browser paths to the SPA shell."""
        if path == "api" or path.startswith("api/"):
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Not found")
        candidate = (frontend_dist / path).resolve()
        if candidate.is_relative_to(frontend_dist) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(frontend_dist / "index.html")
