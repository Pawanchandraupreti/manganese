"""Async SQLAlchemy database engine and session management."""

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

database_url = settings.database_url
# Render Postgres provides a standard ``postgresql://`` URL, while this app
# uses SQLAlchemy's asyncpg driver. Keep local SQLite and explicit driver URLs
# untouched, and adapt the managed Postgres URL at the connection boundary.
if database_url.startswith("postgres://"):
    database_url = "postgresql+asyncpg://" + database_url[len("postgres://"):]
elif database_url.startswith("postgresql://"):
    database_url = "postgresql+asyncpg://" + database_url[len("postgresql://"):]

engine = create_async_engine(
    database_url,
    echo=settings.sql_echo,
    future=True,
)

async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db():
    """Dependency that yields an async database session."""
    async with async_session() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db():
    """Create all tables. Used in dev mode on startup."""
    async with engine.begin() as conn:
        from app import models  # noqa: F401 — register model tables on the shared Base
        await conn.run_sync(Base.metadata.create_all)
        # ``create_all`` does not add columns to existing development databases.
        # Keep the workflow retry counter compatible when upgrading a local DB;
        # production deployments apply the equivalent Alembic migration.
        def ensure_attempt_count(sync_connection):
            columns = {column["name"] for column in inspect(sync_connection).get_columns("agent_tasks")}
            if "attempt_count" not in columns:
                sync_connection.execute(text(
                    "ALTER TABLE agent_tasks ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0"
                ))
        await conn.run_sync(ensure_attempt_count)


async def check_db() -> None:
    """Raise if the configured database cannot execute a trivial query."""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
