"""Best-effort persistence of real LLM provider usage telemetry."""

from app.database import async_session
from app.models.models import LLMCall


async def record_llm_call(*, project_id: str | None, provider: str, model: str, agent_id: str | None,
                          status: str, duration_ms: int, input_tokens: int | None,
                          output_tokens: int | None) -> None:
    async with async_session() as db:
        db.add(LLMCall(
            project_id=project_id, provider=provider, model=model, agent_id=agent_id,
            status=status, duration_ms=duration_ms, input_tokens=input_tokens,
            output_tokens=output_tokens,
        ))
        await db.commit()
