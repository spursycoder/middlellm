"""Week 3 Unit & Async Integration Tests: Tier 2 Parser, Repair, and Four-Clock Streaming."""

from __future__ import annotations

import asyncio
import unittest
from typing import AsyncIterator

from middlellm.config import FourClockTimeouts
from middlellm.middleware import (
    StreamTimeoutError,
    enforce_four_clock_stream,
    parse_and_validate,
    stream_validated_tile,
)
from middlellm.providers import MockLLMProvider
from middlellm.schemas import (
    ActionTileId,
    ExtractedEntityRecord,
    FailureClass,
    LogStandardizationOutput,
    MeetingNotesOutput,
    TrafficLightStatus,
    get_tile_spec,
)


class TestTier2ParserAndRepair(unittest.TestCase):
    def test_clean_json_hits_fast_path_green(self) -> None:
        raw = (
            '{"meeting_topic":"Architecture Sync","key_decisions":["Use SSE"],'
            '"action_items":[{"task":"Benchmark parser","owner":"Stephno","due_date":"2027-01-03","priority":"high"}],'
            '"open_questions":[]}'
        )
        res = parse_and_validate(raw, MeetingNotesOutput)
        self.assertEqual(res.status, TrafficLightStatus.GREEN)
        self.assertFalse(res.telemetry.repair_applied)
        self.assertEqual(res.telemetry.failure_class_detected, FailureClass.NONE)
        self.assertIsNotNone(res.validated_model)

    def test_markdown_wrapped_json_auto_repaired_yellow(self) -> None:
        raw = (
            "Here is the cleaned JSON output:\n```json\n"
            '{"entries":[{"timestamp_iso":"2026-12-28T09:00:00Z","severity":"ERROR",'
            '"service_component":"api.gateway","event_template":"502 Bad Gateway",'
            '"error_code":"502","requires_escalation":true,}],"total_errors_detected":1}\n'
            "```\nLet me know if you need changes."
        )
        res = parse_and_validate(raw, LogStandardizationOutput)
        self.assertEqual(res.status, TrafficLightStatus.YELLOW)
        self.assertTrue(res.telemetry.repair_applied)
        self.assertEqual(res.telemetry.failure_class_detected, FailureClass.SYNTAX_PARSE_ERROR)
        self.assertIsNotNone(res.validated_model)
        self.assertEqual(res.parsed_dict["total_errors_detected"], 1)

    def test_truncated_unclosed_json_repaired_yellow(self) -> None:
        raw = (
            '{"document_type":"order","primary_entity":"Northwind Supplies",'
            '"reference_id":"ORD-77","monetary_amount":199.0,"currency":"USD",'
            '"event_date":"2026-12-22","confidence_flag":"high"'
        )
        res = parse_and_validate(raw, ExtractedEntityRecord)
        self.assertEqual(res.status, TrafficLightStatus.YELLOW)
        self.assertTrue(res.telemetry.repair_applied)
        self.assertEqual(res.parsed_dict["reference_id"], "ORD-77")

    def test_type_coercion_and_extra_key_stripping_yellow(self) -> None:
        raw = (
            '{"document_type":"invoice","primary_entity":"Acme Corp","reference_id":"INV-12",'
            '"monetary_amount":"$250.75","currency":"$","event_date":"2026-12-24",'
            '"confidence_flag":"high","unrequested_commentary":"ignore me"}'
        )
        res = parse_and_validate(raw, ExtractedEntityRecord)
        self.assertEqual(res.status, TrafficLightStatus.YELLOW)
        self.assertEqual(res.parsed_dict["monetary_amount"], 250.75)
        self.assertEqual(res.parsed_dict["currency"], "USD")
        self.assertNotIn("unrequested_commentary", res.parsed_dict)

    def test_unrecoverable_schema_violation_routes_red(self) -> None:
        raw = '{"completely_wrong": true}'
        res = parse_and_validate(raw, ExtractedEntityRecord)
        self.assertEqual(res.status, TrafficLightStatus.RED)
        self.assertIsNone(res.validated_model)
        self.assertGreater(len(res.telemetry.validation_errors), 0)


class TestFourClockStreaming(unittest.IsolatedAsyncioTestCase):
    async def test_first_token_timeout_triggers(self) -> None:
        async def slow_start() -> AsyncIterator[str]:
            await asyncio.sleep(0.15)
            yield '{"ok": true}'

        cfg = FourClockTimeouts(first_token_timeout_s=0.04, idle_gap_timeout_s=0.2, total_request_timeout_s=1.0)
        with self.assertRaises(StreamTimeoutError) as ctx:
            async for _ in enforce_four_clock_stream(slow_start(), cfg):
                pass
        self.assertEqual(ctx.exception.clock_name, "first_token_timeout")

    async def test_idle_gap_timeout_triggers_mid_stream(self) -> None:
        async def mid_stall() -> AsyncIterator[str]:
            yield '{"document_type":'
            await asyncio.sleep(0.15)
            yield '"invoice"}'

        cfg = FourClockTimeouts(first_token_timeout_s=0.2, idle_gap_timeout_s=0.04, total_request_timeout_s=1.0)
        with self.assertRaises(StreamTimeoutError) as ctx:
            async for _ in enforce_four_clock_stream(mid_stall(), cfg):
                pass
        self.assertEqual(ctx.exception.clock_name, "idle_gap_timeout")

    async def test_stream_validated_tile_end_to_end_mock(self) -> None:
        provider = MockLLMProvider()
        spec = get_tile_spec(ActionTileId.LOG_STANDARDIZATION)
        events = []
        async for ev in stream_validated_tile(
            token_stream=provider.stream(spec, "ERROR timeout on DataNode", mock_mode="markdown"),
            schema_model=spec.schema_model,
            tile_id=spec.tile_id.value,
            schema_version=spec.schema_version,
        ):
            events.append(ev)

        event_types = [e.event for e in events]
        self.assertEqual(event_types[0], "status")
        self.assertIn("partial", event_types)
        self.assertIn("validated", event_types)
        self.assertEqual(event_types[-1], "done")
        validated_event = next(e for e in events if e.event == "validated")
        self.assertEqual(validated_event.data["status"], "YELLOW")
        self.assertEqual(validated_event.data["data"]["total_errors_detected"], 1)


if __name__ == "__main__":
    unittest.main()
