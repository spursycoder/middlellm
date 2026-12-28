"""Week 2 Unit Tests: Action-Tile Pydantic v2 Schemas & JSON Schema Compilation."""

from __future__ import annotations

import json
import unittest

from pydantic import ValidationError

from middlellm.schemas import (
    ActionTileId,
    ExtractedEntityRecord,
    LogStandardizationOutput,
    MeetingNotesOutput,
    TILE_REGISTRY,
    get_tile_spec,
)


class TestActionTileSchemas(unittest.TestCase):
    def test_all_three_tiles_compile_to_non_recursive_json_schema(self) -> None:
        self.assertEqual(len(TILE_REGISTRY), 3)
        for tile_id in ActionTileId:
            spec = get_tile_spec(tile_id)
            schema = spec.json_schema()
            self.assertEqual(schema["type"], "object")
            self.assertIn("properties", schema)
            self.assertEqual(schema.get("additionalProperties"), False)
            # Verify clean serialization to JSON Schema Draft 2020-12 compatible JSON
            serialized = json.dumps(schema)
            self.assertGreater(len(serialized), 100)
            # No self-recursive $ref loops
            defs = schema.get("$defs", {})
            for def_name, def_body in defs.items():
                self.assertNotIn(f"#/$defs/{def_name}", json.dumps(def_body))

    def test_log_standardization_enum_sentinel_and_alias_normalization(self) -> None:
        payload = {
            "entries": [
                {
                    "timestamp_iso": "2026-12-27T10:15:00Z",
                    "severity": "warning",
                    "service_component": "nginx.proxy",
                    "event_template": "Upstream latency exceeded <*> ms",
                    "error_code": None,
                    "requires_escalation": False,
                },
                {
                    "timestamp_iso": None,
                    "severity": "unknown",
                    "service_component": "worker.queue",
                    "event_template": "Heartbeat ok",
                    "requires_escalation": False,
                },
            ],
            "total_errors_detected": 0,
        }
        model = LogStandardizationOutput.model_validate(payload)
        self.assertEqual(model.entries[0].severity, "WARN")
        self.assertEqual(model.entries[1].severity, "UNSPECIFIED")

    def test_log_standardization_rejects_extra_fields_and_bad_timestamp(self) -> None:
        with self.assertRaises(ValidationError):
            LogStandardizationOutput.model_validate(
                {
                    "entries": [
                        {
                            "timestamp_iso": "not-a-date",
                            "severity": "ERROR",
                            "service_component": "auth",
                            "event_template": "Login failed",
                            "requires_escalation": True,
                        }
                    ],
                    "total_errors_detected": 1,
                }
            )
        with self.assertRaises(ValidationError):
            LogStandardizationOutput.model_validate(
                {
                    "entries": [
                        {
                            "severity": "INFO",
                            "service_component": "auth",
                            "event_template": "Started",
                            "requires_escalation": False,
                        }
                    ],
                    "total_errors_detected": 0,
                    "extra_hallucinated_key": "boom",
                }
            )

    def test_meeting_notes_defaults_prevent_enum_collapse(self) -> None:
        payload = {
            "meeting_topic": "Sprint Planning",
            "key_decisions": ["Freeze API contract on Friday"],
            "action_items": [{"task": "Update OpenAPI spec", "owner": "", "priority": ""}],
        }
        model = MeetingNotesOutput.model_validate(payload)
        self.assertEqual(model.action_items[0].owner, "Unassigned")
        self.assertEqual(model.action_items[0].priority, "unspecified")
        self.assertIsNone(model.action_items[0].due_date)

    def test_structured_extraction_currency_normalization_and_negative_guard(self) -> None:
        model = ExtractedEntityRecord.model_validate(
            {
                "document_type": "invoice",
                "primary_entity": "IIIT Vendor Corp",
                "reference_id": "INV-901",
                "monetary_amount": 4250.0,
                "currency": "₹",
                "event_date": "2026-12-20",
                "confidence_flag": "high",
            }
        )
        self.assertEqual(model.currency, "INR")
        with self.assertRaises(ValidationError):
            ExtractedEntityRecord.model_validate(
                {
                    "document_type": "invoice",
                    "primary_entity": "Negative Co",
                    "monetary_amount": -10.0,
                    "confidence_flag": "ambiguous",
                }
            )


if __name__ == "__main__":
    unittest.main()
