"""Strict, versioned Pydantic v2 schemas for MiddleLLM's three fixed Action Tiles.

Design principles (Week 2):
1. ConfigDict(extra="forbid") eliminates extraneous hallucinated keys.
2. Explicit unknown/unspecified sentinel enums mitigate enum collapse on ambiguous inputs.
3. Nullable optional fields prevent forced fabrication of missing timestamps, dates, or IDs.
4. All schemas compile cleanly to standard JSON Schema Draft 2020-12 without recursive $defs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, List, Literal, Optional, Type

from pydantic import BaseModel, ConfigDict, Field, field_validator


SCHEMA_VERSION = "1.0.0"

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?$")


class ActionTileId(str, Enum):
    """Fixed Action Tiles exposed to non-technical end users."""

    LOG_STANDARDIZATION = "log_standardization"
    MEETING_NOTES_CLEANUP = "meeting_notes_cleanup"
    STRUCTURED_EXTRACTION = "structured_extraction"


# ---------------------------------------------------------------------------
# Action Tile 1: Log Standardization (Benchmark corpus: Loghub)
# ---------------------------------------------------------------------------
class StandardizedLogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    timestamp_iso: Optional[str] = Field(
        default=None,
        description="ISO-8601 timestamp if present in log line, else null.",
    )
    severity: Literal["DEBUG", "INFO", "WARN", "ERROR", "FATAL", "UNSPECIFIED"] = Field(
        default="UNSPECIFIED",
        description="Normalized log severity; use UNSPECIFIED if absent or ambiguous.",
    )
    service_component: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="Service, daemon, or class name emitting the log.",
    )
    event_template: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Normalized log event message with dynamic variables masked where appropriate.",
    )
    error_code: Optional[str] = Field(
        default=None,
        max_length=64,
        description="Explicit error/HTTP/exit code if present, else null.",
    )
    requires_escalation: bool = Field(
        ...,
        description="True only if severity is ERROR/FATAL or explicit outage/failure is reported.",
    )

    @field_validator("severity", mode="before")
    @classmethod
    def normalize_severity(cls, value: Any) -> Any:
        if isinstance(value, str):
            upper = value.strip().upper()
            aliases = {
                "WARNING": "WARN",
                "ERR": "ERROR",
                "CRITICAL": "FATAL",
                "CRIT": "FATAL",
                "UNKNOWN": "UNSPECIFIED",
                "": "UNSPECIFIED",
            }
            return aliases.get(upper, upper)
        return value

    @field_validator("timestamp_iso")
    @classmethod
    def validate_timestamp(cls, value: Optional[str]) -> Optional[str]:
        if value is None or value == "":
            return None
        if not ISO_DATE_RE.match(value):
            raise ValueError(f"timestamp_iso must be ISO-8601 formatted, got: {value!r}")
        return value


class LogStandardizationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: List[StandardizedLogEntry] = Field(..., min_length=1)
    total_errors_detected: int = Field(..., ge=0)

    @field_validator("total_errors_detected")
    @classmethod
    def validate_error_count_non_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("total_errors_detected cannot be negative")
        return value


# ---------------------------------------------------------------------------
# Action Tile 2: Meeting Notes Cleanup (Benchmark corpus: AMI Meeting Corpus)
# ---------------------------------------------------------------------------
class ActionItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    task: str = Field(..., min_length=3, max_length=400)
    owner: str = Field(default="Unassigned", min_length=1, max_length=120)
    due_date: Optional[str] = Field(
        default=None,
        description="ISO-8601 date (YYYY-MM-DD) or null if no deadline was stated.",
    )
    priority: Literal["low", "medium", "high", "unspecified"] = Field(
        default="unspecified",
        description="Use 'unspecified' when priority is not explicitly discussed.",
    )

    @field_validator("priority", mode="before")
    @classmethod
    def normalize_priority(cls, value: Any) -> Any:
        if isinstance(value, str):
            lower = value.strip().lower()
            aliases = {"unknown": "unspecified", "none": "unspecified", "": "unspecified"}
            return aliases.get(lower, lower)
        return value

    @field_validator("owner", mode="before")
    @classmethod
    def default_empty_owner(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "Unassigned"
        return value


class MeetingNotesOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    meeting_topic: str = Field(..., min_length=2, max_length=240)
    key_decisions: List[str] = Field(default_factory=list)
    action_items: List[ActionItem] = Field(default_factory=list)
    open_questions: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Action Tile 3: Structured Extraction (Business emails, invoices, tickets)
# ---------------------------------------------------------------------------
class ExtractedEntityRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    document_type: Literal["invoice", "support_ticket", "contact_lead", "order", "other"]
    primary_entity: str = Field(..., min_length=1, max_length=200)
    reference_id: Optional[str] = Field(default=None, max_length=100)
    monetary_amount: Optional[float] = Field(default=None, ge=0.0)
    currency: Optional[Literal["USD", "INR", "EUR", "GBP", "OTHER"]] = Field(default=None)
    event_date: Optional[str] = Field(
        default=None,
        description="ISO-8601 date (YYYY-MM-DD) if present, else null.",
    )
    confidence_flag: Literal["high", "ambiguous"] = Field(
        default="high",
        description="Set to 'ambiguous' if source text is contradictory or missing core fields.",
    )

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if isinstance(value, str):
            mapping = {"$": "USD", "₹": "INR", "RS": "INR", "RS.": "INR", "€": "EUR", "£": "GBP"}
            up = value.strip().upper()
            return mapping.get(up, up)
        return value

    @field_validator("event_date")
    @classmethod
    def validate_event_date(cls, value: Optional[str]) -> Optional[str]:
        if value is None or value == "":
            return None
        if not ISO_DATE_RE.match(value):
            raise ValueError(f"event_date must be ISO-8601 formatted, got: {value!r}")
        return value


# ---------------------------------------------------------------------------
# Action Tile Registry
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ActionTileSpec:
    tile_id: ActionTileId
    display_name: str
    description: str
    schema_model: Type[BaseModel]
    system_instruction: str
    schema_version: str = SCHEMA_VERSION

    def json_schema(self) -> dict[str, Any]:
        return self.schema_model.model_json_schema()


TILE_REGISTRY: dict[ActionTileId, ActionTileSpec] = {
    ActionTileId.LOG_STANDARDIZATION: ActionTileSpec(
        tile_id=ActionTileId.LOG_STANDARDIZATION,
        display_name="Standardize Log Data",
        description="Normalize raw system/application logs into structured incident JSON.",
        schema_model=LogStandardizationOutput,
        system_instruction=(
            "You are a deterministic log parser. Return ONLY a valid JSON object matching the "
            "provided JSON Schema. Never include markdown fences or conversational text. "
            "Use severity='UNSPECIFIED' and timestamp_iso=null whenever information is absent."
        ),
    ),
    ActionTileId.MEETING_NOTES_CLEANUP: ActionTileSpec(
        tile_id=ActionTileId.MEETING_NOTES_CLEANUP,
        display_name="Clean Up Meeting Notes",
        description="Transform messy transcripts into decisions, owners, and action items.",
        schema_model=MeetingNotesOutput,
        system_instruction=(
            "You are a deterministic meeting-notes extractor. Return ONLY a valid JSON object "
            "matching the provided JSON Schema. Never fabricate deadlines or priorities; "
            "use owner='Unassigned', due_date=null, and priority='unspecified' if not stated."
        ),
    ),
    ActionTileId.STRUCTURED_EXTRACTION: ActionTileSpec(
        tile_id=ActionTileId.STRUCTURED_EXTRACTION,
        display_name="Structured Data Extraction",
        description="Extract structured records from unstructured business emails, invoices, or tickets.",
        schema_model=ExtractedEntityRecord,
        system_instruction=(
            "You are a deterministic business-record extractor. Return ONLY a valid JSON object "
            "matching the provided JSON Schema. Do not invent missing amounts, dates, or IDs; "
            "set confidence_flag='ambiguous' when fields are unclear."
        ),
    ),
}


def get_tile_spec(tile_id: str | ActionTileId) -> ActionTileSpec:
    resolved = tile_id if isinstance(tile_id, ActionTileId) else ActionTileId(tile_id)
    return TILE_REGISTRY[resolved]
