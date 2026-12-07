"""Authenticated, secret-safe runtime configuration status for Settings UI."""

from fastapi import APIRouter, Depends

from app.auth.dependencies import get_current_user
from app.config import settings
from app.models.models import User


router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


@router.get("/runtime")
async def runtime_settings(current_user: User = Depends(get_current_user)):
    """Expose configuration state only; never return credentials or connection strings."""
    database_backend = settings.database_url.split(":", 1)[0].split("+", 1)[0]
    return {
        "application": {
            "name": settings.app_name,
            "environment": settings.app_env,
            "debug_mode": settings.debug,
            "database_backend": database_backend,
            "upload_limit_mb": settings.max_upload_size_mb,
        },
        "llm": {
            "provider": settings.llm_provider,
            "model": settings.llm_model or "Provider default",
            "api_key_configured": bool(settings.llm_api_key),
            "configuration_source": "environment",
        },
        "security": {
            "account_active": current_user.is_active,
            "account_role": current_user.role,
            "jwt_algorithm": settings.jwt_algorithm,
            "access_token_lifetime_minutes": settings.access_token_expire_minutes,
        },
    }
