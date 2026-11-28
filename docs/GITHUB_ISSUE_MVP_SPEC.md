# MVP Build Spec: Domain-Agnostic AI Mastery Engine (v0.1)

## 1. Vision & Problem Statement

AI has transformed drafting, coding, and synthesis by removing friction—but **learning requires productive cognitive friction**. Existing chatbots fail as learning tools because they dump shallow "tutorial median" summaries, cave to sycophancy, lack persistent memory of what a learner actually understands, and leave learners afraid of *unknown unknowns* (forcing them back to entire books or 40-hour courses even when they only need targeted, production-grade depth).

**Goal:** Build a clean-room, domain-agnostic, local-first AI learning engine (v0.1) that takes any concrete learning goal (plus optional PDFs, docs, RFCs, or codebase paths), compiles an auditable prerequisite graph, enforces evidence-based learning science in deterministic code, verifies deep understanding via an isolated Rubric Grader, and tracks long-term retention via graph-native **FSRS-6**.

> **Reference Context:** We evaluated `LearnHarness` (~97k LOC, AGPL-3.0) and deliberately chose a **clean-room minimal engine (3k–6k LOC)** to fix three structural gaps: (1) unified graph-native FSRS-6 mastery state instead of disconnected flashcards, (2) hard-coded FSM pedagogical gates + isolated grading instead of prompt-only nudges, and (3) an explicit **Coverage Ledger + Depth Auditor** to guarantee auditable completeness.

---

## 2. Core Functional Requirements

### A. Domain-Agnostic Goal-to-Graph Compiler & Depth Architecture
- Accept a user goal (`title`, `domain`, `target_outcome`) and optional primary grounding sources (local PDFs, Markdown files, RFCs, URLs, or local repo paths).
- Compile a bounded **6–15 node Prerequisite DAG** (`concept_nodes`, `concept_edges`) with explicit target depth per node (`awareness`, `working`, `deep_mastery`).
- **Canonical Syllabus Anchoring:** Never generate Concept Specs solely from bare LLM weights. Ground specs in uploaded primary sources or multi-source triangulation (textbook TOCs, RFCs, postmortems, university syllabi).
- **Adversarial Depth Auditor:** Before marking a `ConceptSpec` ready (`depth_audited = 1`), run a second adversarial pass that identifies *"tutorial lies"* (happy-path oversimplifications), injects real failure modes/boundary conditions, and writes 2+ oral-exam-grade attack questions.
- **Explicit Coverage Ledger:** Populate `coverage_ledger` with three buckets:
  - `in_scope` (linked to nodes + source citations)
  - `intentionally_deferred` (explicitly excluded with rationale; user can promote into scope)
  - `untested_edge_case` (known advanced traps not yet verified)
  - Include `recommended_raw_reading` pointers (specific chapter/RFC) where raw immersion is still valuable.

### B. Hard-Coded Learning Science (Deterministic FSM)
Implement and enforce the following in application code (`contracts/fsm.py`), **never** via system prompt alone:
1. **Attempt-Before-Explain Gate (Productive Failure):** `start_node_session` locks full ConceptSpec explanations until the learner submits a non-trivial prediction/mental-model attempt (`>= 20` chars).
2. **Atomic Cognitive Load Budget:** Teaching steps deliver 1 core mental model, key invariants, 1 worked example, and boundary conditions before requiring active output.
3. **Deterministic Hint Ladder (0–3):** Hints escalate cleanly (analogy → targeted sub-question → scaffolded outline). Reaching level 3 or revealing the answer marks `assisted = 1` and blocks mastery progression.
4. **Decoupled Non-Conversational Rubric Grader:** Grading runs in a separate call returning strict `RubricGraderOutput` JSON (`covered_invariants`, `missing_invariants`, `detected_misconceptions`, `upstream_prereq_gap_slug`, `fsrs_rating`).
5. **Prerequisite Drop-Down:** If grading detects an upstream prerequisite gap, pause the parent node (`suspended_parent_node_id`), repair the prerequisite, and return automatically.
6. **Two-Stage Delayed Mastery Lock:** Passing on Day 1 grants `provisional` only. Promotion to `mastered` requires passing a fresh, unassisted `transfer_challenge` or `spot_the_flaw` probe after a minimum **72-hour spacing gap**.

### C. Graph-Native Learner Memory (FSRS-6 + Misconceptions)
- Integrate `py-fsrs` (`fsrs>=6.0.0`) directly onto `learner_node_state` rows in SQLite (`db/schema.sql`).
- Persist `fsrs_stability`, `fsrs_difficulty`, `fsrs_due_at`, `fsrs_card_json`, `mastery_probability`, and structured `misconception_logs`.
- Generate **interleaved daily review queues** mixing due/decaying nodes with 1–2 conceptually adjacent nodes and explicitly injecting unresolved misconceptions into new probes.

### D. Zero-API-Key Consumer Subscription Support
- **v0.1 Primary Path — FastMCP Server (`fastmcp>=4.0`):** Expose the tools in `contracts/mcp_tools.json` so users connect their existing **ChatGPT**, **Claude**, or **Gemini** subscriptions directly to Mastery Engine with zero API keys and zero ToS risk.
- **Local-First Provider Adapters (for Background Compiler / Depth Auditor / Isolated Grader):** Support external CLI delegation (`claude` CLI / `gemini` CLI subprocesses) and optional API key mode, with strict billing isolation (`never_fallback_to_paid_api = 1`) and explicit user consent (`provider_consent`) before running multi-call background tasks.

---

## 3. Non-Goals for v0.1 (Explicitly Cut)
- No gamification (XP, streaks, leaderboards, badges).
- No voice avatars, AI-generated videos, or multi-tenant SaaS auth/billing.
- No Neo4j or heavyweight vector DB infrastructure (SQLite WAL mode is sufficient for v0.1).
- No Electron packaging until the headless core and companion web UI pass retention evals.

---

## 4. Technical Architecture & Starter Contracts

Starter specifications already committed in this repo:
- `AGENTS.md` — Non-negotiable engineering & pedagogical invariants.
- `ARCHITECTURE.md` — Full module design and subscription auth patterns.
- `db/schema.sql` — Validated SQLite schema (10 tables + indexes).
- `contracts/schemas.py` — Pydantic v2 contracts (`ConceptSpec`, `CoverageLedgerEntry`, `DepthAuditReport`, `RubricGraderOutput`).
- `contracts/fsm.py` — Deterministic Tutoring FSM with runnable self-tests.
- `contracts/mcp_tools.json` — MCP server tool definitions.
- `evals/adversarial_eval_rubric.md` — 5 mandatory adversarial pass/fail evals.

**Stack:** Python 3.12+, FastAPI, Pydantic v2, SQLite (`aiosqlite`), `fsrs>=6.0.0`, `fastmcp>=4.0.0`, `pytest`. Companion UI (Milestone 3): Next.js + React Flow.

---

## 5. Phased Implementation Milestones (AI-Agent Execution Plan)

### Milestone 1: Persistence, FSRS-6 Service & Deterministic FSM (Days 1–2)
- [ ] Implement SQLite repository layer executing `db/schema.sql` with injected UTC clock support.
- [ ] Wrap `contracts/fsm.py` in a `TutoringService` enforcing all pedagogical gates and persisting `verification_attempts` + `misconception_logs`.
- [ ] Integrate `py-fsrs` (FSRS-6) Scheduler updating `learner_node_state` on every graded attempt and computing interleaved due queues.
- [ ] Implement FastMCP server exposing all 7 tools in `contracts/mcp_tools.json`.
- [ ] Unit test suite passing 100% offline (`pytest`, `ruff`, `mypy`).

### Milestone 2: Compiler, Depth Auditor, Provider Adapters & Adversarial Evals (Days 3–5)
- [ ] Implement pluggable LLM adapter interface with (a) `ClaudeCLIDelegationAdapter` / `GeminiCLIDelegationAdapter`, (b) mock test adapter, and (c) optional API adapter with strict billing isolation.
- [ ] Implement local source ingestion (Markdown, PDF text extraction, local code files, URL fetch) for canonical grounding.
- [ ] Implement `GoalCompilerService` (DAG + Coverage Ledger) and adversarial `DepthAuditorService`.
- [ ] Implement isolated `RubricGraderService` validating strict `RubricGraderOutput` JSON.
- [ ] Implement and pass all 5 automated/semi-automated tests in `evals/adversarial_eval_rubric.md` across 3 domains (Software Engineering, Economics/Quantitative, General Systems).

### Milestone 3: Companion Mind Map Web UI (Days 6–9)
- [ ] Expose clean FastAPI REST endpoints backing the companion dashboard.
- [ ] Build minimal Next.js + React Flow UI showing:
  - Interactive prerequisite graph color-coded by status (`locked`, `available`, `in_progress`, `provisional`, `mastered`, `decaying`).
  - Inspectable Concept Spec drawer with source citations and tutorial-lie callouts.
  - Interactive Coverage Ledger view with one-click promotion of `intentionally_deferred` topics into scope.
  - Daily interleaved FSRS-6 review queue + 60-second MCP setup guide for ChatGPT, Claude, and Gemini.

### Milestone 4: Dogfooding & Real Retention Validation (Days 10–21)
- [ ] Dogfood on a real work software engineering topic for 14 days using MCP + consumer subscription.
- [ ] Measure & log three real product metrics:
  1. **Answer-Extraction Failure Rate** (target: `0%` hard-gate bypasses).
  2. **Day-7 Unassisted Transfer Pass Rate** (target: `>= 75%` on fresh Spot-the-Flaw / Transfer probes).
  3. **Depth Trust Score** (target: `>= 4/5`—confidence to apply in production without reading an entire textbook).

---

## 6. Definition of Done (v0.1 Acceptance Criteria)
- [ ] All unit tests, FSM self-tests, and `evals/adversarial_eval_rubric.md` checks pass.
- [ ] A user can connect the local FastMCP server to ChatGPT, Claude, or Gemini without API keys and complete a full `Predict -> Teach -> Verify -> Grade -> Provisional` cycle.
- [ ] The system physically blocks explanation access before a genuine prediction attempt and physically blocks `Mastered` status until a `>= 72h` unassisted Transfer/Spot-the-Flaw verification passes.
- [ ] Every compiled learning goal produces an auditable Coverage Ledger with explicit deferred rationales and source-cited, depth-audited Concept Specs.
