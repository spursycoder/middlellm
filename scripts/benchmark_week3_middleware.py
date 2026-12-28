"""Week 3 Reproducible Micro-Benchmark: Tier 2 Validation Middleware Overhead & Repair Rate.

Evaluates 300 deterministic synthetic payloads across all 3 Action Tiles:
- 100 Clean JSON payloads (fast-path)
- 100 Markdown/prose-wrapped & trailing-comma payloads (syntax repair path)
- 100 Truncated / type-coercion payloads (deterministic coercion & repair path)
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from middlellm.middleware import parse_and_validate
from middlellm.schemas import (
    ActionTileId,
    TrafficLightStatus,
    get_tile_spec,
)


def build_cases() -> list[tuple[str, ActionTileId, str]]:
    cases: list[tuple[str, ActionTileId, str]] = []
    for i in range(100):
        tile = [
            ActionTileId.LOG_STANDARDIZATION,
            ActionTileId.MEETING_NOTES_CLEANUP,
            ActionTileId.STRUCTURED_EXTRACTION,
        ][i % 3]

        if tile == ActionTileId.LOG_STANDARDIZATION:
            clean = json.dumps(
                {
                    "entries": [
                        {
                            "timestamp_iso": f"2026-12-27T12:{i % 60:02d}:05Z",
                            "severity": "ERROR" if i % 2 == 0 else "WARN",
                            "service_component": f"hdfs.DataNode-{i % 8}",
                            "event_template": "Block transfer <*> failed after retry",
                            "error_code": f"E{100 + i}",
                            "requires_escalation": i % 2 == 0,
                        }
                    ],
                    "total_errors_detected": 1 if i % 2 == 0 else 0,
                }
            )
            wrapped = f"Sure, here is the standardized log:\n```json\n{clean[:-1]},\n}}\n```"
            truncated = clean[:-2]  # missing closing ]}
        elif tile == ActionTileId.MEETING_NOTES_CLEANUP:
            clean = json.dumps(
                {
                    "meeting_topic": f"Weekly Sync #{i}",
                    "key_decisions": ["Ship middleware v0.3", "Freeze schema v1.0"],
                    "action_items": [
                        {
                            "task": f"Review benchmark suite item {i}",
                            "owner": "Stephno",
                            "due_date": "2027-01-05",
                            "priority": "medium",
                        }
                    ],
                    "open_questions": ["Confirm API rate quota"],
                }
            )
            wrapped = f"Here are the cleaned meeting notes:\n```json\n{clean}\n```\nHope this helps!"
            truncated = clean[:-1]  # unclosed outer brace
        else:
            clean = json.dumps(
                {
                    "document_type": "invoice",
                    "primary_entity": f"Vendor-{i} Pvt Ltd",
                    "reference_id": f"INV-2026-{1000 + i}",
                    "monetary_amount": round(120.5 + i * 3.25, 2),
                    "currency": "INR",
                    "event_date": "2026-12-21",
                    "confidence_flag": "high",
                }
            )
            wrapped = f"Extracted JSON:\n```json\n{clean[:-1]}, }}\n```"
            truncated = json.dumps(
                {
                    "document_type": "invoice",
                    "primary_entity": f"Vendor-{i} Pvt Ltd",
                    "reference_id": f"INV-2026-{1000 + i}",
                    "monetary_amount": f"₹{round(120.5 + i * 3.25, 2)}",
                    "currency": "₹",
                    "event_date": "2026-12-21",
                    "confidence_flag": "high",
                    "extra_llm_note": "auto-stripped",
                }
            )

        cases.append(("clean_json", tile, clean))
        cases.append(("markdown_wrapped", tile, wrapped))
        cases.append(("truncated_or_coerced", tile, truncated))
    return cases


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def main() -> dict:
    cases = build_cases()
    grouped: dict[str, list[dict]] = {
        "clean_json": [],
        "markdown_wrapped": [],
        "truncated_or_coerced": [],
    }

    for bucket, tile_id, payload in cases:
        spec = get_tile_spec(tile_id)
        res = parse_and_validate(payload, spec.schema_model)
        grouped[bucket].append(
            {
                "status": res.status.value,
                "valid": res.validated_model is not None,
                "overhead_ms": res.telemetry.middleware_overhead_ms,
                "parse_ms": res.telemetry.parse_ms,
                "repair_ms": res.telemetry.repair_ms,
                "validate_ms": res.telemetry.validate_ms,
                "parse_path": res.telemetry.parse_path.value,
            }
        )

    summary = {}
    all_latencies = []
    total_valid = 0
    for bucket, rows in grouped.items():
        lat = [r["overhead_ms"] for r in rows]
        all_latencies.extend(lat)
        valid_cnt = sum(1 for r in rows if r["valid"])
        total_valid += valid_cnt
        summary[bucket] = {
            "n": len(rows),
            "valid_count": valid_cnt,
            "compliance_pct": round(100.0 * valid_cnt / len(rows), 2),
            "p50_ms": round(statistics.median(lat), 4),
            "p95_ms": round(percentile(lat, 95), 4),
            "max_ms": round(max(lat), 4),
            "green": sum(1 for r in rows if r["status"] == TrafficLightStatus.GREEN.value),
            "yellow": sum(1 for r in rows if r["status"] == TrafficLightStatus.YELLOW.value),
            "red": sum(1 for r in rows if r["status"] == TrafficLightStatus.RED.value),
        }

    summary["overall"] = {
        "n": len(cases),
        "valid_count": total_valid,
        "compliance_pct": round(100.0 * total_valid / len(cases), 2),
        "p50_ms": round(statistics.median(all_latencies), 4),
        "p95_ms": round(percentile(all_latencies, 95), 4),
        "max_ms": round(max(all_latencies), 4),
    }

    out_path = Path("docs/week3_benchmark_summary.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    main()
