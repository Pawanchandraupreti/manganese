"""
LLM Provider Abstraction — supports OpenAI, Google, Anthropic, and a demo mode.
"""

from __future__ import annotations

import json
import logging
import re
from time import perf_counter
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import settings


_DEMO_MESSAGE = (
    "No language model is configured. Use the deterministic analytical tool results; "
    "demo mode does not produce geological or production findings."
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Provider configuration helpers
# ---------------------------------------------------------------------------

_PROVIDER_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
}

_DEFAULT_MODELS: dict[str, str] = {
    "openai": "gpt-4o-mini",
    "google": "gemini-2.0-flash",
    "anthropic": "claude-sonnet-4-20250514",
    "demo": "demo",
}


# ---------------------------------------------------------------------------
# LLMProvider
# ---------------------------------------------------------------------------

@dataclass
class LLMProvider:
    """Unified interface for multiple LLM backends."""

    provider: str = field(default_factory=lambda: settings.llm_provider)
    api_key: str | None = field(default_factory=lambda: settings.llm_api_key)
    model: str | None = None

    def __post_init__(self) -> None:
        if self.provider not in _DEFAULT_MODELS:
            raise ValueError(f"Unsupported LLM provider: {self.provider}")
        if self.model is None:
            self.model = settings.llm_model or _DEFAULT_MODELS[self.provider]

    # ----- public API -----

    async def generate(self, prompt: str, system_prompt: str | None = None, *,
                       project_id: str | None = None, agent_id: str | None = None) -> str:
        """Generate a text completion."""
        if self.provider == "demo":
            return _DEMO_MESSAGE
        started = perf_counter()
        status_value = "failed"
        usage: dict[str, int | None] = {}
        try:
            self._require_api_key()
            result, usage = await self._call_api(prompt, system_prompt)
            status_value = "completed"
            return result
        finally:
            await self._record_call(project_id, agent_id, status_value,
                                    round((perf_counter() - started) * 1000), usage)

    async def generate_structured(
        self,
        prompt: str,
        system_prompt: str | None = None,
        response_schema: dict | None = None,
        *,
        project_id: str | None = None,
        agent_id: str | None = None,
    ) -> dict:
        """Generate a structured (JSON) response."""
        schema_hint = ""
        if response_schema:
            schema_hint = (
                "\n\nRespond with valid JSON matching this schema:\n"
                + json.dumps(response_schema, indent=2)
            )
        full_prompt = prompt + schema_hint

        if self.provider == "demo":
            return {"mode": "demo", "message": _DEMO_MESSAGE}
        started = perf_counter()
        status_value = "failed"
        usage: dict[str, int | None] = {}
        try:
            self._require_api_key()
            raw, usage = await self._call_api(full_prompt, system_prompt)
            result = self._parse_json(raw)
            status_value = "completed"
            return result
        finally:
            await self._record_call(project_id, agent_id, status_value,
                                    round((perf_counter() - started) * 1000), usage)

    def _require_api_key(self) -> None:
        if not self.api_key:
            raise ValueError(f"LLM_API_KEY is required for provider {self.provider!r}")

    # ----- internals -----

    async def _call_api(self, prompt: str, system_prompt: str | None) -> tuple[str, dict[str, int | None]]:
        if self.provider == "anthropic":
            return await self._call_anthropic(prompt, system_prompt)
        return await self._call_openai_compat(prompt, system_prompt)

    async def _call_openai_compat(self, prompt: str, system_prompt: str | None) -> tuple[str, dict[str, int | None]]:
        """Call an OpenAI-compatible chat completions endpoint."""
        url = _PROVIDER_URLS.get(self.provider, _PROVIDER_URLS["openai"])
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.3,
            "max_tokens": 4096,
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"], _normalize_usage(data.get("usage"))

    async def _call_anthropic(self, prompt: str, system_prompt: str | None) -> tuple[str, dict[str, int | None]]:
        """Call the Anthropic messages API."""
        url = _PROVIDER_URLS["anthropic"]
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key or "",
            "anthropic-version": "2023-06-01",
        }
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": 4096,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system_prompt:
            payload["system"] = system_prompt

        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data["content"][0]["text"], _normalize_usage(data.get("usage"), anthropic=True)

    async def _record_call(self, project_id: str | None, agent_id: str | None, status_value: str,
                           duration_ms: int, usage: dict[str, int | None]) -> None:
        try:
            from app.observability.service import record_llm_call
            await record_llm_call(
                project_id=project_id, provider=self.provider, model=self.model or "",
                agent_id=agent_id, status=status_value, duration_ms=max(0, duration_ms),
                input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"),
            )
        except Exception:
            logger.exception("Could not persist LLM telemetry")

    @staticmethod
    def _parse_json(raw: str) -> dict:
        """Best-effort JSON extraction from LLM output."""
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            # Try to extract a JSON block from markdown fences
            match = re.search(r"```(?:json)?\s*\n(.*?)```", raw, re.DOTALL)
            if match:
                return json.loads(match.group(1))
            # Try to find first { ... }
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if match:
                return json.loads(match.group(0))
            return {"raw_response": raw}


def _normalize_usage(raw: Any, *, anthropic: bool = False) -> dict[str, int | None]:
    if not isinstance(raw, dict):
        return {"input_tokens": None, "output_tokens": None}
    input_key, output_key = (("input_tokens", "output_tokens") if anthropic
                             else ("prompt_tokens", "completion_tokens"))
    input_tokens, output_tokens = raw.get(input_key), raw.get(output_key)
    return {
        "input_tokens": input_tokens if isinstance(input_tokens, int) and input_tokens >= 0 else None,
        "output_tokens": output_tokens if isinstance(output_tokens, int) and output_tokens >= 0 else None,
    }
