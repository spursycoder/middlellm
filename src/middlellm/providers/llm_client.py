"""Async LLM provider abstraction (OpenAI-compatible cloud APIs + deterministic Mock provider)."""

from __future__ import annotations

import asyncio
import json
from abc import ABC, abstractmethod
from typing import AsyncIterator, Optional

from middlellm.config import Settings
from middlellm.schemas.action_tiles import ActionTileId, ActionTileSpec


class BaseLLMProvider(ABC):
    """Interface for streaming and non-streaming cloud LLM completion providers."""

    @abstractmethod
    async def generate(
        self, spec: ActionTileSpec, raw_text: str, mock_mode: Optional[str] = None
    ) -> str:
        raise NotImplementedError

    @abstractmethod
    async def stream(
        self, spec: ActionTileSpec, raw_text: str, mock_mode: Optional[str] = None
    ) -> AsyncIterator[str]:
        raise NotImplementedError


MOCK_CLEAN_PAYLOADS: dict[ActionTileId, str] = {
    ActionTileId.LOG_STANDARDIZATION: json.dumps(
        {
            "entries": [
                {
                    "timestamp_iso": "2026-12-27T14:22:10Z",
                    "severity": "ERROR",
                    "service_component": "hdfs.DataNode",
                    "event_template": "Receiving block <*> failed due to timeout",
                    "error_code": "IO_TIMEOUT",
                    "requires_escalation": True,
                }
            ],
            "total_errors_detected": 1,
        }
    ),
    ActionTileId.MEETING_NOTES_CLEANUP: json.dumps(
        {
            "meeting_topic": "Q1 Remote Control Design Review",
            "key_decisions": ["Adopt curved ergonomic casing", "Use standard AAA batteries"],
            "action_items": [
                {
                    "task": "Finalize CAD prototype dimensions",
                    "owner": "Industrial Designer",
                    "due_date": "2027-01-12",
                    "priority": "high",
                }
            ],
            "open_questions": ["Confirm supplier cost for rubberized buttons"],
        }
    ),
    ActionTileId.STRUCTURED_EXTRACTION: json.dumps(
        {
            "document_type": "invoice",
            "primary_entity": "Acme Cloud Systems",
            "reference_id": "INV-2026-8841",
            "monetary_amount": 1499.50,
            "currency": "USD",
            "event_date": "2026-12-18",
            "confidence_flag": "high",
        }
    ),
}


class MockLLMProvider(BaseLLMProvider):
    """Deterministic local provider simulating clean, wrapped, malformed, and coerced LLM outputs."""

    def _build_payload(self, spec: ActionTileSpec, mock_mode: Optional[str]) -> str:
        mode = (mock_mode or "clean").lower()
        clean = MOCK_CLEAN_PAYLOADS[spec.tile_id]
        if mode == "clean":
            return clean
        if mode == "markdown":
            return f"Sure! Here is the structured JSON you requested:\n```json\n{clean}\n```\nHope that helps!"
        if mode == "malformed":
            # Trailing comma + unclosed outer brace + conversational wrapper
            broken = clean[:-1] + ", "
            return f"Output:\n{broken}"
        if mode == "type_coercion" and spec.tile_id == ActionTileId.STRUCTURED_EXTRACTION:
            return json.dumps(
                {
                    "document_type": "invoice",
                    "primary_entity": "Acme Cloud Systems",
                    "reference_id": "INV-2026-8841",
                    "monetary_amount": "$1499.50",
                    "currency": "$",
                    "event_date": "2026-12-18",
                    "confidence_flag": "high",
                    "hallucinated_extra_note": "should be stripped",
                }
            )
        if mode == "invalid":
            return '{"unexpected": "structure", "missing_required": true}'
        return clean

    async def generate(
        self, spec: ActionTileSpec, raw_text: str, mock_mode: Optional[str] = None
    ) -> str:
        await asyncio.sleep(0.002)
        return self._build_payload(spec, mock_mode)

    async def stream(
        self, spec: ActionTileSpec, raw_text: str, mock_mode: Optional[str] = None
    ) -> AsyncIterator[str]:
        payload = self._build_payload(spec, mock_mode)
        chunk_size = 24
        for i in range(0, len(payload), chunk_size):
            await asyncio.sleep(0.001)
            yield payload[i : i + chunk_size]


class OpenAICompatibleProvider(BaseLLMProvider):
    """Async httpx client for OpenAI-compatible Chat Completions endpoints (OpenAI, Gemini, vLLM)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _build_messages(self, spec: ActionTileSpec, raw_text: str) -> list[dict[str, str]]:
        schema_str = json.dumps(spec.json_schema(), separators=(",", ":"))
        return [
            {
                "role": "system",
                "content": f"{spec.system_instruction}\n\nJSON Schema:\n{schema_str}",
            },
            {"role": "user", "content": raw_text},
        ]

    async def generate(
        self, spec: ActionTileSpec, raw_text: str, mock_mode: Optional[str] = None
    ) -> str:
        import httpx

        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.settings.model,
            "temperature": 0.0,
            "messages": self._build_messages(spec, raw_text),
        }
        async with httpx.AsyncClient(timeout=self.settings.timeouts.total_request_timeout_s) as client:
            resp = await client.post(
                f"{self.settings.api_base.rstrip('/')}/chat/completions",
                headers=headers,
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

    async def stream(
        self, spec: ActionTileSpec, raw_text: str, mock_mode: Optional[str] = None
    ) -> AsyncIterator[str]:
        import httpx

        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.settings.model,
            "temperature": 0.0,
            "stream": True,
            "messages": self._build_messages(spec, raw_text),
        }
        async with httpx.AsyncClient(timeout=self.settings.timeouts.total_request_timeout_s) as client:
            async with client.stream(
                "POST",
                f"{self.settings.api_base.rstrip('/')}/chat/completions",
                headers=headers,
                json=body,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    payload = line[6:].strip()
                    if payload == "[DONE]":
                        break
                    chunk = json.loads(payload)
                    delta = chunk["choices"][0].get("delta", {}).get("content")
                    if delta:
                        yield delta


def create_provider(settings: Settings) -> BaseLLMProvider:
    if settings.provider == "openai_compatible":
        return OpenAICompatibleProvider(settings)
    return MockLLMProvider()
