"""Authenticated HTTP access to allowlisted deterministic analytical tools."""

from fastapi import APIRouter, Depends, HTTPException
from app.analytical_tools.registry import TOOL_REGISTRY, list_tools
from app.auth.dependencies import get_current_user
from app.models.models import User

router = APIRouter(prefix="/api/v1/tools", tags=["analytical-tools"])
PUBLIC_TOOLS = {name for name in TOOL_REGISTRY if name.startswith(("reserve.", "production."))}


@router.get("")
async def list_analytical_tools(_: User = Depends(get_current_user)):
    return [item for item in list_tools() if item["name"] in PUBLIC_TOOLS]


@router.post("/{tool_name:path}/execute")
async def execute_analytical_tool(tool_name: str, payload: dict,
                                  _: User = Depends(get_current_user)):
    if tool_name not in PUBLIC_TOOLS:
        raise HTTPException(status_code=404, detail="Analytical tool not found")
    result = TOOL_REGISTRY[tool_name].execute(payload)
    if result.status == "failed":
        raise HTTPException(status_code=422, detail=result.error or "Analytical input is invalid")
    return result.model_dump(mode="json")
