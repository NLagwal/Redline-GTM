# Redline GTM — Master Engineering & Subagent Execution Plan

## 1. Mission & Product Philosophy
**Redline GTM** is an adversarial, evidence-grounded GTM and positioning auditor for early-stage founders. Unlike single-shot AI copywriters that optimize for speed-to-draft, Redline GTM optimizes for **conviction before copy**.

It ingests a startup's landing page and 2–3 competitors, separates verifiable claims from marketing fluff, enforces **two mandatory human judgment checkpoints**, and only synthesizes a final positioning brief + validation experiments after the founder clears both gates.

**Target Outcome:** A production-ready, modular, reproducible web app with deterministic citation checking, strict Pydantic schemas, persistent state, and a golden test suite.

---

## 2. Subagent Orchestration Topology
The **Orchestrator Agent** MUST spawn the following specialized subagents to execute in parallel where dependencies allow. Enforce strict interface contracts (Section 4) before merging outputs.

| Subagent ID | Role | Primary Responsibilities | Dependencies |
| :--- | :--- | :--- | :--- |
| **`agent-architect`** | System & Schema Lead | Define Pydantic v2 models, SQLite/Postgres schema, FastAPI routes, state-machine transition rules, and `.env.example`. | None (Runs first) |
| **`agent-ingestion`** | Scraping & VoC Engineer | Build multi-source scraper (`trafilatura` + Playwright JS fallback), raw-text fallback, chunking pipeline, and normalized `SourceChunk` storage. | `agent-architect` |
| **`agent-analysis`** | Extraction & Verification Engineer | Implement structured LLM extraction (`google-genai` / Gemini 2.5 Flash + optional Ollama/Groq adapter), deterministic Python scoring, and substring/fuzzy **Citation Guard**. | `agent-architect` |
| **`agent-gates`** | State Machine & Coach Engineer | Build Gate 1 (Evidence Triage) & Gate 2 (Forced Positioning Trade-off) backend logic, mutual-exclusivity validator, and lightweight rationale pushback prompt. | `agent-architect`, `agent-analysis` |
| **`agent-synthesis`** | Brief & Experiment Generator | Implement Stage 4 synthesis constrained strictly to kept evidence + chosen angle + rationale. Export clean Markdown and PDF audit trails. | `agent-gates` |
| **`agent-frontend`** | UI/UX Engineer | Build split-pane **Evidence vs. Decision** UI (Next.js or Streamlit—default to Next.js + Tailwind if building full quality, or Streamlit if prioritizing rapid single-runtime deployment), progress bar, inline quote highlights, and preloaded demo mode. | `agent-architect` (mocks first, then real API) |
| **`agent-qa-eval`** | Evaluation & Security Lead | Build 5-SaaS golden test dataset, automated regression tests (JSON validity, citation grounding, mutual exclusivity), bias disclosure logic, and end-to-end smoke tests. | All core agents |

### Execution Waves
- **Wave 1 (Blocking):** `agent-architect` locks schemas, API contracts, and repo skeleton.
- **Wave 2 (Parallel):** `agent-ingestion`, `agent-analysis`, `agent-frontend` (against mock contracts), and `agent-qa-eval` (golden dataset creation).
- **Wave 3 (Sequential/Parallel):** `agent-gates` → `agent-synthesis` → wire `agent-frontend` to live backend.
- **Wave 4 (Verification):** `agent-qa-eval` runs full regression suite, citation-guard stress tests, and deployment check.

---

## 3. Target Repository Structure
```text
redline-gtm/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI entrypoint
│   │   ├── config.py                # Env vars, model adapters (Gemini / Groq / Ollama)
│   │   ├── schemas.py               # Pydantic v2 contracts (SourceChunk, Claim, etc.)
│   │   ├── db.py                    # SQLite/Postgres persistence & audit history
│   │   ├── state_machine.py         # Locked transitions: input -> gate1 -> gate2 -> final
│   │   ├── services/
│   │   │   ├── scraper.py           # trafilatura + Playwright fallback + chunker
│   │   │   ├── extractor.py         # Claim, CompetitorGap, VoC extraction
│   │   │   ├── citation_guard.py    # Deterministic substring/fuzzy quote verifier
│   │   │   ├── scoring.py           # Deterministic Differentiation & Proof Coverage math
│   │   │   ├── gate_coach.py        # Gate 2 rationale quality check
│   │   │   └── synthesizer.py       # Hero narrative, battlecard, 3 experiments, export
│   │   └── routes/
│   │       └── audits.py            # REST endpoints for creating/advancing audits
│   ├── requirements.txt
│   └── tests/
│       ├── golden_datasets/         # 5 benchmark SaaS teardowns (JSON)
│       ├── test_citation_guard.py
│       ├── test_state_machine.py
│       └── test_eval_suite.py
├── frontend/                        # Next.js (App Router + Tailwind) or Streamlit app
├── .env.example
└── README.md

```

---

## 4. Core Data Contracts (`schemas.py`)

`agent-architect` must implement these exact contracts (or backward-compatible extensions):

* **`SourceChunk`**: `id`, `audit_id`, `role` (`startup` | `competitor` | `voc`), `source_url`, `page_type`, `text_snippet`, `captured_at`.
* **`Claim`**: `id`, `text`, `category` (`speed` | `cost` | `compliance` | `roi` | `ux` | `other`), `proof_level` (`Proven` | `Vague` | `Unbacked`), `source_chunk_id`, `exact_quote`.
* **`CompetitorGap`**: `id`, `claim_id`, `competitor_name`, `gap_type` (`commodity_noise` | `credibility_gap` | `undercut` | `advantage`), `competitor_quote`, `source_chunk_id`, `severity` (`High` | `Medium` | `Low`), `triage_status` (`keep` | `reject` | `pending`), `user_weight` (`High` | `Medium` | `Low` | `null`), `founder_note` (`str | null`).
* **`PositioningAngle`**: `id`, `name`, `who_it_wins`, `required_proof`, `gives_up`, `conflicts_with` (`list[str]`).
* **`Gate2Decision`**: `selected_angle_id`, `rationale`, `coach_feedback` (`str | null`), `approved` (`bool`).
* **`Experiment`**: `id`, `hypothesis`, `channel`, `sample_size`, `pass_threshold`, `fail_threshold`, `checklist_7_day` (`list[str]`).
* **`AuditBrief`**: `audit_id`, `differentiation_score`, `proof_coverage_ratio`, `hero_variants` (`list`), `objection_faq` (`list`), `experiments` (`list[Experiment]`), `decision_audit_trail`, `bias_disclosures` (`list[str]`).

---

## 5. Technical Specifications by Stage

### Stage 1: Ingestion & Normalization (`agent-ingestion`)

* Accept URLs **or** raw pasted text for startup + 2–3 competitors.
* Primary fetch: `trafilatura`. Automatic fallback: headless Playwright for client-side rendered SPAs.
* Strip navbars, cookie banners, footers. Chunk cleanly with metadata + timestamps.
* Include a zero-latency **Load Preloaded SaaS Demo** endpoint/dataset so live demos never fail on bot-blocked sites.

### Stage 2: Extraction, Scoring & Citation Guard (`agent-analysis`)

* Use strict JSON schema output via `google-genai` (`gemini-2.5-flash` default). Support swappable provider interface for free/open-weight models (Groq, Ollama).
* **`citation_guard.py`:** Deterministically verify that every `exact_quote` and `competitor_quote` exists in its referenced `SourceChunk.text_snippet` (normalized substring or fuzzy ratio >= 0.85). Reject or flag hallucinated quotes before returning to the UI.
* **`scoring.py`:** Compute `differentiation_score` and `proof_coverage_ratio` purely in Python—never ask the LLM to invent scores.

### Stage 3: Human Judgment Gates (`agent-gates`)

* State machine (`state_machine.py`) **physically blocks** Stage 4 synthesis until:
1. **Gate 1:** Every `CompetitorGap` has `triage_status` set to `keep` or `reject` (no `pending` items).
2. **Gate 2:** Exactly one `PositioningAngle` is selected AND `rationale` passes a minimum substance check. If generic (e.g., "sounds best"), `gate_coach.py` returns one pushback question (*"Which specific buyer segment are you accepting losing here?"*) before unlocking.



### Stage 4: Synthesis & Exports (`agent-synthesis`)

* Prompt context MUST include **only**: kept gaps, founder notes, selected angle, and validated rationale.
* Output:
1. 3 Hero Headline/Subheadline variants (`Direct`, `Challenger`, `Proof-led`) tied to specific audit findings.
2. Objection-handling FAQ / Battlecard answering kept competitor gaps.
3. 3 Falsifiable Validation Experiments with numeric pass/fail thresholds and 7-day checklists.
4. Timestamped **Decision Audit Trail** (what was rejected, what was kept, and why).


* Support export to clean `.md` and `.pdf`.

### Responsible AI & Bias Disclosures (`agent-qa-eval`)

* Automatically attach a disclosure notice whenever VoC/review inputs skew heavily negative (survivorship/complaint bias on public forums).
* Clearly distinguish scraped claims from unverified founder assertions.
* Run automated regression tests against 5 benchmark SaaS teardowns (CRM, dev-tool, fintech, compliance, consumer app).

---

## 6. Subagent Handoff Protocol & Done Criteria

1. **No stubbed dead ends:** Every endpoint must either call real logic or clearly gate behind a documented demo flag.
2. **Contract-first PRs:** Subagents must not modify `schemas.py` without coordinating through `agent-architect`.
3. **Definition of Done:**
* All 4 stages transition cleanly in `state_machine.py`, rejecting out-of-order requests with `409 Conflict`.
* `test_citation_guard.py` passes with 100% rejection of fabricated quotes.
* `test_eval_suite.py` passes JSON schema validation across all 5 golden datasets.
* Preloaded demo runs end-to-end (Input → Gate 1 → Gate 2 → Final Brief export) in under 60 seconds with zero paid APIs.
* `README.md` documents local setup, env vars, architecture diagram, and known limitations.



```

