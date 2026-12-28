"""Runtime settings and Four-Clock Timeout Budget for MiddleLLM."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class FourClockTimeouts:
    """Explicit four-clock timeout policy for asynchronous LLM streaming."""

    first_token_timeout_s: float = 10.0
    idle_gap_timeout_s: float = 5.0
    total_request_timeout_s: float = 60.0
    keepalive_interval_s: float = 15.0


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables."""

    provider: str = "mock"
    api_base: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = "gpt-4o-mini"
    timeouts: FourClockTimeouts = FourClockTimeouts()

    @classmethod
    def from_env(cls) -> "Settings":
        timeouts = FourClockTimeouts(
            first_token_timeout_s=float(os.getenv("MIDDLELLM_FIRST_TOKEN_TIMEOUT_S", "10.0")),
            idle_gap_timeout_s=float(os.getenv("MIDDLELLM_IDLE_GAP_TIMEOUT_S", "5.0")),
            total_request_timeout_s=float(os.getenv("MIDDLELLM_TOTAL_REQUEST_TIMEOUT_S", "60.0")),
            keepalive_interval_s=float(os.getenv("MIDDLELLM_KEEPALIVE_INTERVAL_S", "15.0")),
        )
        return cls(
            provider=os.getenv("MIDDLELLM_PROVIDER", "mock"),
            api_base=os.getenv("MIDDLELLM_API_BASE", "https://api.openai.com/v1"),
            api_key=os.getenv("MIDDLELLM_API_KEY", ""),
            model=os.getenv("MIDDLELLM_MODEL", "gpt-4o-mini"),
            timeouts=timeouts,
        )
