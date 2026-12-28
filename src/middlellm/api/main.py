"""Tier 2 FastAPI Service with Native SSE Streaming & Strict Action-Tile Validation (Week 3)."""

from __future__ import annotations

import json
import time
from typing import Any, AsyncIterable

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from middlellm import __version__
from middlellm.config import Settings
from middlellm.middleware.parser import parse_and_validate
from middlellm.middleware.streaming import stream_validated_tile
from middlellm.providers.llm_client import create_provider
from middlellm.schemas.action_tiles import ActionTileId, TILE_REGISTRY, get_tile_spec
from middlellm.schemas.taxonomy import TileExecuteRequest, TileExecuteResponse

# FastAPI v0.135+ native Server-Sent Events support with graceful fallback
try:
    from fastapi.sse import EventSourceResponse, ServerSentEvent  # type: ignore

    HAS_NATIVE_SSE = True
except ImportError:  # pragma: no cover
    EventSourceResponse = None
    ServerSentEvent = None
    HAS_NATIVE_SSE = False


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    provider = create_provider(cfg)

    app = FastAPI(
        title="MiddleLLM — Tier 2 Deterministic Validation Middleware",
        version=__version__,
        description=(
            "Asynchronous FastAPI + Pydantic v2 validation middleware exposing strict "
            "no-code Action Tiles over unconstrained cloud LLM APIs."
        ),
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "provider": cfg.provider,
            "native_fastapi_sse": HAS_NATIVE_SSE,
            "timeouts": {
                "first_token_s": cfg.timeouts.first_token_timeout_s,
                "idle_gap_s": cfg.timeouts.idle_gap_timeout_s,
                "total_request_s": cfg.timeouts.total_request_timeout_s,
                "keepalive_s": cfg.timeouts.keepalive_interval_s,
            },
        }

    @app.get("/v1/tiles")
    async def list_tiles() -> dict[str, Any]:
        return {
            "tiles": [
                {
                    "tile_id": spec.tile_id.value,
                    "display_name": spec.display_name,
                    "description": spec.description,
                    "schema_version": spec.schema_version,
                    "json_schema": spec.json_schema(),
                }
                for spec in TILE_REGISTRY.values()
            ]
        }

    @app.post("/v1/tiles/{tile_id}/execute", response_model=TileExecuteResponse)
    async def execute_tile(tile_id: str, req: TileExecuteRequest) -> TileExecuteResponse:
        try:
            spec = get_tile_spec(tile_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown Action Tile '{tile_id}'. Valid tiles: {[t.value for t in ActionTileId]}",
            ) from exc

        t0 = time.perf_counter()
        raw_output = await provider.generate(spec, req.raw_text, mock_mode=req.mock_mode)
        llm_latency_ms = (time.perf_counter() - t0) * 1000.0

        result = parse_and_validate(raw_output, spec.schema_model, llm_latency_ms=llm_latency_ms)
        return TileExecuteResponse(
            tile_id=spec.tile_id.value,
            schema_version=spec.schema_version,
            status=result.status,
            data=result.parsed_dict if result.validated_model is not None else None,
            raw_fallback=None if result.validated_model is not None else raw_output,
            telemetry=result.telemetry,
        )

    if HAS_NATIVE_SSE:

        @app.post("/v1/tiles/{tile_id}/stream", response_class=EventSourceResponse)
        async def stream_tile_native(
            tile_id: str, req: TileExecuteRequest
        ) -> AsyncIterable[ServerSentEvent]:
            try:
                spec = get_tile_spec(tile_id)
            except ValueError as exc:
                raise HTTPException(status_code=404, detail=f"Unknown Action Tile '{tile_id}'") from exc

            token_iter = provider.stream(spec, req.raw_text, mock_mode=req.mock_mode)
            async for ev in stream_validated_tile(
                token_stream=token_iter,
                schema_model=spec.schema_model,
                tile_id=spec.tile_id.value,
                schema_version=spec.schema_version,
                timeouts=cfg.timeouts,
            ):
                yield ServerSentEvent(data=ev.data, event=ev.event)

    else:

        @app.post("/v1/tiles/{tile_id}/stream")
        async def stream_tile_fallback(tile_id: str, req: TileExecuteRequest) -> StreamingResponse:
            try:
                spec = get_tile_spec(tile_id)
            except ValueError as exc:
                raise HTTPException(status_code=404, detail=f"Unknown Action Tile '{tile_id}'") from exc

            async def event_bytes() -> AsyncIterable[bytes]:
                token_iter = provider.stream(spec, req.raw_text, mock_mode=req.mock_mode)
                async for ev in stream_validated_tile(
                    token_stream=token_iter,
                    schema_model=spec.schema_model,
                    tile_id=spec.tile_id.value,
                    schema_version=spec.schema_version,
                    timeouts=cfg.timeouts,
                ):
                    frame = f"event: {ev.event}\ndata: {json.dumps(ev.data)}\n\n"
                    yield frame.encode("utf-8")

            return StreamingResponse(
                event_bytes(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

    return app


app = create_app()
