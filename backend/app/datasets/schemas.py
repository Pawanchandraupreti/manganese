"""Public dataset response schemas."""

from datetime import datetime
from typing import Any

from app.analytical_tools.base import AnalyticalModel


class DatasetRead(AnalyticalModel):
    id: str
    project_id: str
    name: str
    type: str
    file_name: str
    file_size: int | None
    status: str
    metadata: dict[str, Any]
    created_at: datetime
