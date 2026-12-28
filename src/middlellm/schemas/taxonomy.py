"""Formal 3-Class LLM Structured-Output Failure Taxonomy & Telemetry Schemas.

Grounded in empirical literature (Week 1-2):
- Chavan (2026, arXiv:2609.23742): CD-rescuable vs. CD-resistant failure archetypes
- Singh et al. (2026, arXiv:2604.25359): SOB syntactic vs. semantic value gap
- Tenckhoff et al. (2026, arXiv:2602.14743): LLMStructBench error severity tiers
"""

from __future__ import annotations

from enum import Enum
from typing import Any, List, Optional
from pydantic import BaseModel, Field


class FailureClass(str, Enum):
    """Three-class failure taxonomy mapped to MiddleLLM tiers."""

    NONE = "none"
    SYNTAX_PARSE_ERROR = "syntax_parse_error"
    TYPE_COERCION_MISMATCH = "type_coercion_mismatch"
    SEMANTIC_DRIFT_HOLLOW_RESCUE = "semantic_drift_hollow_rescue"


class ParsePath(str, Enum):
    """Execution path taken inside Tier 2 Validation Middleware."""

    FAST_PATH_ORJSON = "fast_path_orjson"
    FAST_PATH_STDLIB = "fast_path_stdlib"
    REPAIRED_JSON_REPAIR = "repaired_json_repair"
    REPAIRED_HEURISTIC = "repaired_heuristic"
    FAILED = "failed"


class TrafficLightStatus(str, Enum):
    """User-facing reliability signal (Tier 3 integration completed in Week 4)."""

    GREEN = "GREEN"
    YELLOW = "YELLOW"
    RED = "RED"


class MiddlewareTelemetry(BaseModel):
    """Per-request timing and diagnostic metadata for benchmark instrumentation."""

    parse_path: ParsePath
    failure_class_detected: FailureClass = FailureClass.NONE
    repair_applied: bool = False
    parse_ms: float = Field(..., ge=0.0)
    repair_ms: float = Field(0.0, ge=0.0)
    validate_ms: float = Field(..., ge=0.0)
    middleware_overhead_ms: float = Field(..., ge=0.0)
    llm_latency_ms: float = Field(0.0, ge=0.0)
    validation_errors: List[str] = Field(default_factory=list)


class TileExecuteRequest(BaseModel):
    """Incoming payload from a non-technical user selecting an Action Tile."""

    raw_text: str = Field(..., min_length=1, max_length=32000)
    mock_mode: Optional[str] = Field(
        default=None,
        description="Optional mock scenario for testing: clean | markdown | malformed | type_coercion | invalid",
    )


class TileExecuteResponse(BaseModel):
    """Standardized response envelope returned by Tier 2 middleware."""

    tile_id: str
    schema_version: str
    status: TrafficLightStatus
    data: Optional[dict[str, Any]] = None
    raw_fallback: Optional[str] = None
    telemetry: MiddlewareTelemetry
