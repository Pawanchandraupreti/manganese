"""Application configuration loaded from environment variables."""

from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Application
    app_name: str = "Manganese Intelligence"
    app_env: str = "development"
    debug: bool = True
    sql_echo: bool = False
    secret_key: str = "dev-secret-key-change-in-production"
    jwt_secret_key: Optional[str] = None
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440

    # Database
    database_url: str = "sqlite+aiosqlite:///./manganese_dev.db"

    # CORS
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # File uploads
    upload_dir: str = "./uploads"
    max_upload_size_mb: int = Field(default=100, ge=1, le=2048)

    # LLM Provider
    llm_provider: str = "demo"
    llm_api_key: Optional[str] = None
    llm_model: Optional[str] = None

    # ChromaDB
    chroma_persist_dir: str = "./chroma_data"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def auth_secret_key(self) -> str:
        return self.jwt_secret_key or self.secret_key

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
