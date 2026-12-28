"""Tier 2 Validation Middleware: Fast-path parsing, deterministic repair, and Pydantic v2 validation.

Execution order:
1. Fast-path binary JSON parse via `orjson.loads` (falls back to stdlib `json.loads`).
2. On syntax/wrapper failure, deterministic repair via `json_repair.repair_json(..., stream_stable=True)`
   (with an internal pure-Python fallback heuristic when running in minimal environments).
3. Strict Pydantic v2 `model_validate` with microsecond-accurate latency telemetry.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Optional, Tuple, Type

from pydantic import BaseModel, ValidationError

from middlellm.schemas.taxonomy import (
    FailureClass,
    MiddlewareTelemetry,
    ParsePath,
    TrafficLightStatus,
)

try:
    import orjson  # type: ignore
except ImportError:  # pragma: no cover
    orjson = None

try:
    import json_repair  # type: ignore
except ImportError:  # pragma: no cover
    json_repair = None


CODE_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)
TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")
SINGLE_QUOTE_KEY_RE = re.compile(r"([{,]\s*)'([^'\\]+)'(\s*:)")
PYTHON_BOOL_NONE_RE = re.compile(r"(:\s*)(True|False|None)(\s*[,}\]])")


@dataclass
class ParseValidationResult:
    """Result container from Tier 2 deterministic parsing & validation."""

    status: TrafficLightStatus
    validated_model: Optional[BaseModel]
    parsed_dict: Optional[dict[str, Any]]
    telemetry: MiddlewareTelemetry


def _extract_json_region(raw_text: str) -> str:
    """Strip markdown fences and conversational preamble/postamble around JSON."""
    text = raw_text.strip()
    fence_match = CODE_FENCE_RE.search(text)
    if fence_match:
        text = fence_match.group(1).strip()

    first_brace = text.find("{")
    if first_brace != -1:
        text = text[first_brace:]

    # Trim trailing prose after the last closing brace if balanced
    last_brace = text.rfind("}")
    if last_brace != -1 and last_brace < len(text) - 1:
        # Only trim if braces up to last_brace are at least balanced
        candidate = text[: last_brace + 1]
        if candidate.count("{") <= candidate.count("}"):
            text = candidate

    return text


def _close_unterminated_structures(text: str) -> str:
    """Deterministically close truncated JSON strings, arrays, and objects (stream-stable)."""
    in_string = False
    escape = False
    stack: list[str] = []

    for ch in text:
        if escape:
            escape = False
            continue
        if ch == "\\" and in_string:
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if not in_string:
            if ch in "{[":
                stack.append("}" if ch == "{" else "]")
            elif ch in "}]" and stack and stack[-1] == ch:
                stack.pop()

    repaired = text
    if in_string:
        repaired += '"'
    # Strip dangling trailing comma or colon before closing
    repaired = re.sub(r"[,:]\s*$", "", repaired)
    while stack:
        repaired += stack.pop()
    return repaired


def _heuristic_repair_json(raw_text: str) -> Any:
    """Pure-Python deterministic repair fallback mirroring core json_repair heuristics."""
    cleaned = _extract_json_region(raw_text)
    cleaned = SINGLE_QUOTE_KEY_RE.sub(r'\1"\2"\3', cleaned)
    py_lit = {"True": "true", "False": "false", "None": "null"}
    cleaned = PYTHON_BOOL_NONE_RE.sub(
        lambda m: f"{m.group(1)}{py_lit[m.group(2)]}{m.group(3)}",
        cleaned,
    )
    cleaned = TRAILING_COMMA_RE.sub(r"\1", cleaned)
    cleaned = _close_unterminated_structures(cleaned)
    cleaned = TRAILING_COMMA_RE.sub(r"\1", cleaned)
    return json.loads(cleaned)


def _coerce_scalars_for_schema(data: Any, schema_model: Type[BaseModel]) -> Tuple[Any, bool]:
    """Safe scalar coercion & disallowed-key stripping prior to Pydantic validation."""
    if not isinstance(data, dict):
        return data, False

    coerced = False
    allowed_fields = set(schema_model.model_fields.keys())
    cleaned: dict[str, Any] = {}

    for k, v in data.items():
        if k not in allowed_fields:
            coerced = True
            continue
        # Handle stringified boolean/numeric scalars safely
        if isinstance(v, str):
            low = v.strip().lower()
            field_info = schema_model.model_fields[k]
            annotation_str = str(field_info.annotation)
            if "bool" in annotation_str and low in {"yes", "no", "true", "false", "1", "0"}:
                cleaned[k] = low in {"yes", "true", "1"}
                coerced = True
                continue
            if "float" in annotation_str:
                stripped_num = re.sub(r"[^0-9.-]", "", v)
                if stripped_num:
                    try:
                        cleaned[k] = float(stripped_num)
                        if stripped_num != v:
                            coerced = True
                        continue
                    except ValueError:
                        pass
            if "int" in annotation_str and v.strip().isdigit():
                cleaned[k] = int(v.strip())
                coerced = True
                continue
        cleaned[k] = v

    return cleaned, coerced


def repair_partial_json_for_stream(accumulated_text: str) -> Optional[dict[str, Any]]:
    """Stream-stable partial JSON extraction for incremental SSE previews."""
    if not accumulated_text or "{" not in accumulated_text:
        return None
    try:
        if json_repair is not None:
            obj = json_repair.repair_json(
                accumulated_text,
                return_objects=True,
                stream_stable=True,
                skip_json_loads=True,
            )
            return obj if isinstance(obj, dict) else None
        obj = _heuristic_repair_json(accumulated_text)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def parse_and_validate(
    raw_text: str,
    schema_model: Type[BaseModel],
    llm_latency_ms: float = 0.0,
) -> ParseValidationResult:
    """Run Tier 2 fast-path parsing, deterministic repair, and strict Pydantic v2 validation."""
    t_start = time.perf_counter()
    parsed_obj: Any = None
    parse_path = ParsePath.FAILED
    failure_class = FailureClass.NONE
    repair_applied = False
    repair_ms = 0.0

    # Stage 1: Fast-path strict JSON parsing
    t_parse_0 = time.perf_counter()
    try:
        if orjson is not None:
            parsed_obj = orjson.loads(raw_text)
            parse_path = ParsePath.FAST_PATH_ORJSON
        else:
            parsed_obj = json.loads(raw_text)
            parse_path = ParsePath.FAST_PATH_STDLIB
    except Exception:
        parsed_obj = None
    parse_ms = (time.perf_counter() - t_parse_0) * 1000.0

    # Stage 2: Deterministic JSON repair fallback
    if parsed_obj is None:
        failure_class = FailureClass.SYNTAX_PARSE_ERROR
        repair_applied = True
        t_rep_0 = time.perf_counter()
        try:
            if json_repair is not None:
                parsed_obj = json_repair.repair_json(
                    raw_text,
                    return_objects=True,
                    stream_stable=True,
                    skip_json_loads=True,
                )
                parse_path = ParsePath.REPAIRED_JSON_REPAIR
            else:
                parsed_obj = _heuristic_repair_json(raw_text)
                parse_path = ParsePath.REPAIRED_HEURISTIC
        except Exception as exc:
            repair_ms = (time.perf_counter() - t_rep_0) * 1000.0
            total_ms = (time.perf_counter() - t_start) * 1000.0
            return ParseValidationResult(
                status=TrafficLightStatus.RED,
                validated_model=None,
                parsed_dict=None,
                telemetry=MiddlewareTelemetry(
                    parse_path=ParsePath.FAILED,
                    failure_class_detected=FailureClass.SYNTAX_PARSE_ERROR,
                    repair_applied=True,
                    parse_ms=round(parse_ms, 4),
                    repair_ms=round(repair_ms, 4),
                    validate_ms=0.0,
                    middleware_overhead_ms=round(total_ms, 4),
                    llm_latency_ms=round(llm_latency_ms, 4),
                    validation_errors=[f"Unrecoverable JSON syntax error: {exc}"],
                ),
            )
        repair_ms = (time.perf_counter() - t_rep_0) * 1000.0

    if not isinstance(parsed_obj, dict):
        total_ms = (time.perf_counter() - t_start) * 1000.0
        return ParseValidationResult(
            status=TrafficLightStatus.RED,
            validated_model=None,
            parsed_dict=None,
            telemetry=MiddlewareTelemetry(
                parse_path=ParsePath.FAILED,
                failure_class_detected=FailureClass.SYNTAX_PARSE_ERROR,
                repair_applied=repair_applied,
                parse_ms=round(parse_ms, 4),
                repair_ms=round(repair_ms, 4),
                validate_ms=0.0,
                middleware_overhead_ms=round(total_ms, 4),
                llm_latency_ms=round(llm_latency_ms, 4),
                validation_errors=[f"Expected JSON object root, got {type(parsed_obj).__name__}"],
            ),
        )

    # Stage 3: Strict Pydantic v2 validation (with one safe schema-coercion pass on mismatch)
    t_val_0 = time.perf_counter()
    try:
        model_instance = schema_model.model_validate(parsed_obj)
        validate_ms = (time.perf_counter() - t_val_0) * 1000.0
        total_ms = (time.perf_counter() - t_start) * 1000.0
        status = TrafficLightStatus.YELLOW if repair_applied else TrafficLightStatus.GREEN
        return ParseValidationResult(
            status=status,
            validated_model=model_instance,
            parsed_dict=model_instance.model_dump(mode="json"),
            telemetry=MiddlewareTelemetry(
                parse_path=parse_path,
                failure_class_detected=failure_class,
                repair_applied=repair_applied,
                parse_ms=round(parse_ms, 4),
                repair_ms=round(repair_ms, 4),
                validate_ms=round(validate_ms, 4),
                middleware_overhead_ms=round(total_ms, 4),
                llm_latency_ms=round(llm_latency_ms, 4),
                validation_errors=[],
            ),
        )
    except ValidationError as first_err:
        # Attempt deterministic scalar coercion / extra-key pruning
        coerced_dict, did_coerce = _coerce_scalars_for_schema(parsed_obj, schema_model)
        if did_coerce:
            try:
                model_instance = schema_model.model_validate(coerced_dict)
                validate_ms = (time.perf_counter() - t_val_0) * 1000.0
                total_ms = (time.perf_counter() - t_start) * 1000.0
                detected = (
                    failure_class
                    if failure_class != FailureClass.NONE
                    else FailureClass.TYPE_COERCION_MISMATCH
                )
                return ParseValidationResult(
                    status=TrafficLightStatus.YELLOW,
                    validated_model=model_instance,
                    parsed_dict=model_instance.model_dump(mode="json"),
                    telemetry=MiddlewareTelemetry(
                        parse_path=parse_path,
                        failure_class_detected=detected,
                        repair_applied=True,
                        parse_ms=round(parse_ms, 4),
                        repair_ms=round(repair_ms, 4),
                        validate_ms=round(validate_ms, 4),
                        middleware_overhead_ms=round(total_ms, 4),
                        llm_latency_ms=round(llm_latency_ms, 4),
                        validation_errors=[],
                    ),
                )
            except ValidationError as second_err:
                err_to_report = second_err
        else:
            err_to_report = first_err

        validate_ms = (time.perf_counter() - t_val_0) * 1000.0
        total_ms = (time.perf_counter() - t_start) * 1000.0
        formatted_errors = [
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in err_to_report.errors()
        ]
        return ParseValidationResult(
            status=TrafficLightStatus.RED,
            validated_model=None,
            parsed_dict=parsed_obj,
            telemetry=MiddlewareTelemetry(
                parse_path=parse_path,
                failure_class_detected=FailureClass.TYPE_COERCION_MISMATCH,
                repair_applied=repair_applied,
                parse_ms=round(parse_ms, 4),
                repair_ms=round(repair_ms, 4),
                validate_ms=round(validate_ms, 4),
                middleware_overhead_ms=round(total_ms, 4),
                llm_latency_ms=round(llm_latency_ms, 4),
                validation_errors=formatted_errors,
            ),
        )
