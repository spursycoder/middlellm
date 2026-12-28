"""Four-Clock Timeout Architecture & Stream-Stable SSE Event Generator (Week 3).

Enforces independent timeouts so slow first-token queueing is clearly distinguished
from mid-stream stalls and hard overall latency ceilings:
1. First-token timeout (`first_token_timeout_s`)
2. Inter-token idle-gap timeout (`idle_gap_timeout_s`)
3. Total request ceiling (`total_request_timeout_s`)
4. Proxy keepalive heartbeat interval (`keepalive_interval_s`)
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator, Optional, Type

from pydantic import BaseModel

from middlellm.config import FourClockTimeouts
from middlellm.middleware.parser import parse_and_validate, repair_partial_json_for_stream


class StreamTimeoutError(TimeoutError):
    """Typed timeout identifying which of the four clocks tripped."""

    def __init__(self, clock_name: str, elapsed_s: float) -> None:
        self.clock_name = clock_name
        self.elapsed_s = elapsed_s
        super().__init__(f"Stream exceeded {clock_name} after {elapsed_s:.3f}s")


@dataclass
class StreamEvent:
    """Protocol-agnostic SSE frame emitted by Tier 2 streaming pipeline."""

    event: str
    data: dict[str, Any]


async def enforce_four_clock_stream(
    token_stream: AsyncIterator[str],
    timeouts: FourClockTimeouts,
) -> AsyncIterator[str]:
    """Wrap an async token generator with independent first-token, idle-gap, and total clocks."""
    t0 = time.perf_counter()
    got_first_token = False
    iterator = token_stream.__aiter__()

    while True:
        elapsed = time.perf_counter() - t0
        remaining_total = timeouts.total_request_timeout_s - elapsed
        if remaining_total <= 0:
            raise StreamTimeoutError("total_request_timeout", elapsed)

        step_limit = (
            timeouts.idle_gap_timeout_s if got_first_token else timeouts.first_token_timeout_s
        )
        effective_timeout = min(step_limit, remaining_total)

        try:
            chunk = await asyncio.wait_for(iterator.__anext__(), timeout=effective_timeout)
        except StopAsyncIteration:
            break
        except asyncio.TimeoutError as exc:
            now_elapsed = time.perf_counter() - t0
            if now_elapsed >= timeouts.total_request_timeout_s:
                raise StreamTimeoutError("total_request_timeout", now_elapsed) from exc
            clock = "idle_gap_timeout" if got_first_token else "first_token_timeout"
            raise StreamTimeoutError(clock, now_elapsed) from exc

        got_first_token = True
        yield chunk


async def stream_validated_tile(
    token_stream: AsyncIterator[str],
    schema_model: Type[BaseModel],
    tile_id: str,
    schema_version: str,
    timeouts: Optional[FourClockTimeouts] = None,
) -> AsyncIterator[StreamEvent]:
    """Stream partial JSON previews safely and conclude with strict Pydantic v2 validation."""
    cfg = timeouts or FourClockTimeouts()
    t0 = time.perf_counter()
    chunks: list[str] = []
    last_preview: Optional[dict[str, Any]] = None
    last_keepalive = t0

    yield StreamEvent(
        event="status",
        data={"phase": "streaming_started", "tile_id": tile_id, "schema_version": schema_version},
    )

    try:
        async for chunk in enforce_four_clock_stream(token_stream, cfg):
            chunks.append(chunk)
            now = time.perf_counter()
            if now - last_keepalive >= cfg.keepalive_interval_s:
                last_keepalive = now
                yield StreamEvent(event="keepalive", data={"elapsed_ms": round((now - t0) * 1000.0, 2)})

            accumulated = "".join(chunks)
            preview = repair_partial_json_for_stream(accumulated)
            if preview is not None and preview != last_preview:
                last_preview = preview
                yield StreamEvent(event="partial", data={"preview": preview})
    except StreamTimeoutError as err:
        yield StreamEvent(
            event="error",
            data={
                "status": "RED",
                "clock_tripped": err.clock_name,
                "message": str(err),
                "raw_partial": "".join(chunks),
            },
        )
        yield StreamEvent(event="done", data={"ok": False})
        return

    llm_latency_ms = (time.perf_counter() - t0) * 1000.0
    raw_output = "".join(chunks)
    result = parse_and_validate(raw_output, schema_model, llm_latency_ms=llm_latency_ms)

    yield StreamEvent(
        event="validated" if result.validated_model is not None else "fallback",
        data={
            "tile_id": tile_id,
            "schema_version": schema_version,
            "status": result.status.value,
            "data": result.parsed_dict if result.validated_model is not None else None,
            "raw_fallback": None if result.validated_model is not None else raw_output,
            "telemetry": result.telemetry.model_dump(mode="json"),
        },
    )
    yield StreamEvent(event="done", data={"ok": result.validated_model is not None})
