# Redline GTM

Adversarial, evidence-grounded GTM and positioning auditor for early-stage founders. Redline GTM separates verifiable claims from marketing fluff, shows competitor gaps against cited source text, and **blocks final synthesis behind two human judgment gates**.

- **Stage 1 — Input & ingestion:** scrape URLs (trafilatura, lxml fallback, optional headless Playwright fallback) or accept pasted raw text, then clean and chunk sources with metadata and timestamps.
- **Stage 2 — Extraction & verification:** strict Pydantic v2 contracts, swappable LLM providers (`google-genai` Gemini 2.5 Flash default, Groq, Ollama) with an offline deterministic heuristic fallback, a deterministic **Citation Guard**, and Python-only scoring.
- **Stage 3 — Mandatory gates:** Gate 1 requires every competitor gap to be kept or rejected. Gate 2 requires exactly one positioning angle plus a substantive trade-off rationale; a generic rationale gets one targeted coach pushback.
- **Stage 4 — Synthesis & export:** final brief with 3 hero variants, objection-handling battlecard FAQ, 3 falsifiable validation experiments with 7-day checklists, a timestamped decision audit trail, bias disclosures, and Markdown/PDF export.

The preloaded demo is completely offline: **no paid APIs, no network calls**.

![Redline GTM demo walkthrough](redline_gtm_demo.gif)

## Architecture

```mermaid
flowchart LR
  UI[Next.js split-pane UI] --> API[FastAPI routes]
  API --> SM[Locked state machine]
  API --> DB["(SQLite)"]
  API --> ING[Scraper + chunker]
  ING --> EXT[Extractor + providers]
  EXT --> CG[Citation guard]
  EXT --> SC[Scoring + bias]
  SM --> GATE[Gate 1 and Gate 2 coaches]
  GATE --> SYN["Synthesizer + MD/PDF export"]
  SYN --> DB
```

### Repository layout

```text
redline-gtm/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI entrypoint, CORS, health
│   │   ├── config.py            # Env-driven settings + provider config
│   │   ├── schemas.py           # Strict Pydantic v2 contracts
│   │   ├── db.py                # SQLite persistence + audit history snapshots
│   │   ├── state_machine.py     # Locked input -> gate1 -> gate2 -> final
│   │   ├── demo_corpus.py       # Offline demo dataset (Cadence CRM vs incumbents)
│   │   ├── services/
│   │   │   ├── scraper.py       # Fetch/clean/chunk sources
│   │   │   ├── extractor.py     # Claims, competitor gaps, positioning angles
│   │   │   ├── providers.py     # Gemini / Groq / Ollama / deterministic heuristic
│   │   │   ├── citation_guard.py# Deterministic exact/normalized/fuzzy quote checks
│   │   │   ├── scoring.py       # Differentiation + proof coverage math
│   │   │   ├── bias.py          # Responsible-AI disclosures
│   │   │   ├── gate_coach.py    # Gate 2 rationale substance + pushback
│   │   │   └── synthesizer.py   # Brief synthesis, Markdown/PDF export
│   │   └── routes/audits.py     # REST endpoints
│   ├── requirements.txt
│   └── tests/
│       ├── golden_datasets/     # 5 benchmark SaaS teardowns
│       ├── test_citation_guard.py
│       ├── test_state_machine.py
│       └── test_eval_suite.py
├── frontend/                    # Next.js App Router + Tailwind UI
├── .env.example
└── README.md
```

## Quick start

Prerequisites: Python 3.11+ and Node.js 20+.

```bash
cp .env.example .env

# Backend
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
# Optional: browser for JS-rendered pages
# playwright install chromium
cd backend && uvicorn app.main:app --reload --port 8000

# Frontend (separate terminal)
cd frontend
cp .env.example .env.local   # only needed if API is not on localhost:8000
npm install
npm run dev
```

Open `http://localhost:3000`. Click **Load Preloaded SaaS Demo** to run the full flow without any API key.

### Using the demo without any LLM key

Set `LLM_PROVIDER=heuristic` (or keep `DEMO_MODE=true`) to force the deterministic offline extractor. If a configured provider has no API key or fails, extraction automatically falls back to the heuristic provider and records a `ValidationIssue`. The `/api/audits/demo` endpoint always uses the offline heuristic path.

## Environment variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `APP_ENV` | `development` | `development`, `test`, or `production` |
| `DEMO_MODE` | `false` | Prefer offline demo behavior |
| `CORS_ORIGINS` | localhost:3000/8501 | Comma-separated allowed browser origins |
| `DATABASE_URL` | `sqlite:///./data/redline.db` | SQLite path; `sqlite:///:memory:` supported for tests |
| `LLM_PROVIDER` | `gemini` | `gemini`, `groq`, `ollama`, `openai_compatible`, `heuristic`, or `demo` (`openai` / `local` alias `openai_compatible`) |
| `GEMINI_API_KEY` | empty | Google Gemini API key |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model |
| `GROQ_API_KEY` | empty | Groq API key |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Groq model |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local Ollama endpoint |
| `OLLAMA_MODEL` | `llama3.1:8b` | Ollama model |
| `OPENAI_COMPATIBLE_BASE_URL` | `http://localhost:11434/v1` | OpenAI-style endpoint base or full `/chat/completions` URL (`OPENAI_BASE_URL` also accepted) |
| `OPENAI_COMPATIBLE_API_KEY` | empty | Optional bearer token (`OPENAI_API_KEY` also accepted) |
| `OPENAI_COMPATIBLE_MODEL` | `local-model` | Model id sent to the endpoint (`OPENAI_MODEL` also accepted) |
| `LLM_TIMEOUT_SECONDS` | `240` | Per-provider request timeout |
| `MAX_SOURCES` | `8` | Maximum sources per audit |
| `SCRAPE_TIMEOUT_SECONDS` | `20` | Per-URL scraping timeout |

Frontend: `NEXT_PUBLIC_API_BASE_URL` (default `http://localhost:8000`).

## API flow

All routes are under `/api/audits` except health.

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/health` | Service health + demo mode |
| `POST` | `/api/audits` | Create audit from startup + 2–3 competitors (+ optional VoC); returns audit at `gate1` |
| `POST` | `/api/audits/demo` | Create preloaded offline demo audit at `gate1` |
| `GET` | `/api/audits` | List stored audits |
| `GET` | `/api/audits/{id}` | Get full audit aggregate |
| `GET` | `/api/audits/{id}/history` | Persisted audit history snapshots |
| `PATCH` | `/api/audits/{id}/gaps/{gap_id}` | Gate 1 triage: `triage_status` (`keep`/`reject`), `user_weight`, `founder_note` |
| `POST` | `/api/audits/{id}/advance` | Locked stage advance (`gate1` → `gate2`, etc.) |
| `POST` | `/api/audits/{id}/gate2/decision` | Select one angle + rationale; pushback or approve and synthesize |
| `GET` | `/api/audits/{id}/export?format=markdown\|pdf` | Export final brief |

Out-of-order or blocked actions return **409 Conflict**. Unknown audits return **404**. Invalid payloads return **422**.

### Gate rules

1. **Gate 1:** every `CompetitorGap` must have `triage_status` set to `keep` or `reject`; `pending` blocks advancing to Gate 2.
2. **Gate 2:** exactly one valid `PositioningAngle` must be selected and the rationale must pass a deterministic substance check. Generic rationales (for example "sounds best") receive the pushback question *"Which specific buyer segment are you accepting losing here?"* and remain at Gate 2 until revised.
3. **Final:** only reachable through an approved Gate 2 decision; synthesis then runs and stores the brief.

### Scoring and citation guard

- **`proof_coverage_ratio`** = Proven claims ÷ total claims (0–1).
- **`differentiation_score`** = 0–100 weighted average over active gaps: gap type (`advantage` 1.0, `undercut` 0.8, `credibility_gap` 0.7, `commodity_noise` 0.2), severity (High 1.0, Medium 0.65, Low 0.35), optional founder weight (High 1.0, Medium 0.7, Low 0.4, unset 0.75). Once triage exists, only `keep` gaps count.
- **Citation Guard** checks every `exact_quote` and `competitor_quote` against its referenced `SourceChunk.text_snippet`: exact substring, normalized substring, or fuzzy similarity ≥ 0.85 (quotes shorter than 8 normalized characters require an exact/normalized match). Hallucinated quotes are dropped/flagged before reaching the UI.
- Scores are computed in Python; the LLM is never asked to invent numeric scores.

## Testing

```bash
cd backend && python -m pytest tests -q
# or from repo root:
python -m pytest backend/tests -q
```

Current suite: **92 tests** covering citation guard fabrication rejection, locked state transitions and 409s, Gate 2 pushback/approval, the 5 golden SaaS teardown datasets, and the full demo API journey including Markdown/PDF exports and history.

```bash
cd frontend && npm run typecheck && npm run build
```

## Responsible AI & bias disclosures

- When VoC/review inputs skew heavily negative, the brief attaches a disclosure that public review forums over-represent complaints (survivorship/complaint bias).
- Startup claims labeled `Vague` or `Unbacked` produce a disclosure distinguishing unverified founder assertions from scraped/verified evidence.
- Missing VoC input is disclosed so founders know conclusions rely on vendor-authored pages.
- Citation quotes are deterministically verified; rejected gaps are excluded from hero copy, FAQ, and experiments (only referenced in the audit trail).

## Known limitations

- Persistence is SQLite via stdlib `sqlite3`; a PostgreSQL `DATABASE_URL` is detected but currently falls back to local SQLite. No authentication or multi-user isolation.
- LLM extraction supports Gemini, Groq, Ollama, and generic OpenAI-compatible `/chat/completions` endpoints (LM Studio, vLLM, llama.cpp, Ollama `/v1`, etc.), but the offline deterministic heuristic fallback is the zero-key path; heuristic classification is keyword/sentence based, not semantic. Tests not requiring network exercise the heuristic path.
- Scraping handles server-rendered pages with httpx + trafilatura/lxml. JavaScript-heavy pages need the optional Playwright dependency and a local Chromium/Chrome; bot-protected sites may still fail and return ingestion `ValidationIssue` records instead of chunks.
- PDF export uses reportlab when installed and a pure-stdlib fallback otherwise; layout is intentionally plain text and does not render charts or rich tables.
- The deterministic demo and heuristic angles/experiments are templates; with real LLM providers, strict Pydantic validation and citation filtering still guard outputs, but quality depends on the selected model and source content.
- Single-instance deployments only: no background job queue; audit creation runs ingestion/extraction in the request lifecycle (demo stays well under 60 seconds).
