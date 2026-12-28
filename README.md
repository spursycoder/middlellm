# MiddleLLM — A No-Code Deterministic Wrapper for Everyday Users

**IIIT Dharwad — M.Tech Data Science & Artificial Intelligence (2026–27)**  
- **Student:** Aastle J S Stephno (`25MDA253`)  
- **Academic Mentor:** Dr. Shruti P Maralappanavar  
- **Repository:** https://github.com/spursycoder/middlellm  

---

## Project Overview

Unconstrained Large Language Models (LLMs) are probabilistic generators whose outputs frequently fluctuate between valid structured records and conversational text that breaks downstream business pipelines. **MiddleLLM** bridges the *Accessibility of Determinism* gap by sitting between non-technical users and cloud LLM APIs through a decoupled **3-Tier Architecture**:

1. **Tier 1 — No-Code Front-End UI (Planned Week 6):** Fixed **Action Tiles** (*Log Standardization*, *Meeting Notes Cleanup*, *Structured Extraction*) mapped to strict hidden schemas—zero prompt engineering required.
2. **Tier 2 — Asynchronous Validation Middleware (Implemented Week 3):** FastAPI (`v0.135+` native SSE streaming) + `orjson` fast-path parser + `json-repair` (`stream_stable=True`) fallback + Rust-backed Pydantic v2 schema validation with a **Four-Clock Timeout Architecture**.
3. **Tier 3 — Autonomous Error-Recovery Loop (Planned Week 4):** Traffic Light Protocol (**Green** 1st-pass valid, **Yellow** auto-repaired via deterministic repair or bounded retry, **Red** safe fallback flag).

---

## Progress Status (Weeks 1–3 Complete)

| Week | Milestone | Status | Artifacts |
| :--- | :--- | :--- | :--- |
| **Week 1** | Registration, Repo/Overleaf Setup & Extended 11-Paper Literature Survey | Done | `docs/week1_to_week3_log.md`, Overleaf Ch. 1–2 |
| **Week 2** | 3-Class Failure Taxonomy & Strict Pydantic v2 Action-Tile Schemas | Done | `src/middlellm/schemas/`, `tests/test_schemas.py` |
| **Week 3** | Tier 2 FastAPI SSE Middleware, Tiered Parser & Four-Clock Timeouts | Done | `src/middlellm/middleware/`, `src/middlellm/api/`, `tests/test_parser_and_middleware.py`, `scripts/benchmark_week3_middleware.py` |

---

## Quick Start

```bash
# 1. Create virtual environment & install dependencies
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e .

# 2. Run unit & async streaming tests
pytest -v

# 3. Run the Week 3 middleware latency micro-benchmark (300 payloads)
python scripts/benchmark_week3_middleware.py

# 4. Launch the Tier 2 FastAPI Validation Middleware (defaults to Mock provider)
uvicorn middlellm.api.main:app --reload --port 8000
```

### Example API Calls

```bash
# Inspect registered Action Tiles and compiled JSON Schemas
curl http://localhost:8000/v1/tiles

# Execute Log Standardization Action Tile (simulating markdown-wrapped LLM output)
curl -X POST http://localhost:8000/v1/tiles/log_standardization/execute \
  -H "Content-Type: application/json" \
  -d '{"raw_text": "2026-12-27 14:22:10 ERROR hdfs.DataNode timeout", "mock_mode": "markdown"}'

# Stream real-time SSE partial previews + final Pydantic validation
curl -N -X POST http://localhost:8000/v1/tiles/meeting_notes_cleanup/stream \
  -H "Content-Type: application/json" \
  -d '{"raw_text": "Decided to use curved casing. Designer to finish CAD by Jan 12.", "mock_mode": "clean"}'
```

---

## Repository Structure

```text
middlellm/
├── src/middlellm/
│   ├── config.py                # Env settings + Four-Clock Timeout Budget
│   ├── schemas/
│   │   ├── action_tiles.py      # Strict Pydantic v2 schemas for all 3 Action Tiles
│   │   └── taxonomy.py          # 3-Class failure taxonomy & telemetry envelopes
│   ├── middleware/
│   │   ├── parser.py            # Fast-path orjson -> json-repair -> Pydantic v2
│   │   └── streaming.py         # Four-Clock Timeout wrapper & SSE event stream
│   ├── providers/
│   │   └── llm_client.py        # OpenAI-compatible async client + MockLLMProvider
│   └── api/
│       └── main.py              # FastAPI v0.135+ SSE & JSON execution endpoints
├── tests/
│   ├── test_schemas.py
│   └── test_parser_and_middleware.py
├── scripts/
│   └── benchmark_week3_middleware.py
└── docs/
    ├── week1_to_week3_log.md
    └── week3_benchmark_summary.json
```
