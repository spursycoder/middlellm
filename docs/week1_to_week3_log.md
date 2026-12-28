# MiddleLLM Engineering & Research Log (Weeks 1–3)

## Week 1 — Setup & Extended Literature Survey
- Initialized GitHub repository (`spursycoder/middlellm`) and synchronized IIIT Dharwad Overleaf Phase-1 template.
- Verified and expanded the literature base from 6 core anchors to 11 peer-reviewed / 2023–2026 works, adding Tam et al. (2024), StructEval (Yang et al., TMLR 2026), LLMStructBench (Tenckhoff et al., 2026), The Structured Output Benchmark / SOB (Singh et al., 2026), and Chavan (2026).
- Corrected two citation metadata discrepancies from the initial draft (`wang2025json` -> Geng et al. 2025 JSONSchemaBench `arXiv:2501.10868`; `wang2024guaranteed` -> Kim et al. ICLR 2025 GUARD `arXiv:2410.06716`).

## Week 2 — 3-Class Failure Taxonomy & Action-Tile Schemas
- Formalized three LLM structured-output failure classes: (1) Parse-Breaking Syntax Errors, (2) Rescuable Type-Coercion / Structural Misplacement Errors, and (3) Grammar-Resistant Semantic Drift ("Hollow Rescues" & Enum Collapse).
- Implemented strict Pydantic v2 models (`ConfigDict(extra="forbid")`, explicit `"UNSPECIFIED"` / `"unspecified"` sentinels, nullable optional fields) for all three Action Tiles.
- Verified clean compilation to standard JSON Schema Draft 2020-12 with zero recursive `$defs` loops.

## Week 3 — Tier 2 Asynchronous Validation Middleware
- Built FastAPI Tier 2 service supporting native Server-Sent Events (`fastapi.sse.EventSourceResponse` with `StreamingResponse` compatibility shim).
- Implemented tiered fast-path JSON parsing (`orjson` -> `json-repair` with `stream_stable=True` -> Pydantic v2 validation + safe scalar coercion).
- Engineered the Four-Clock Timeout wrapper (`first_token_timeout_s=10.0`, `idle_gap_timeout_s=5.0`, `total_request_timeout_s=60.0`, `keepalive_interval_s=15.0`).
- Executed automated unit/async tests and the 300-payload latency micro-benchmark.
