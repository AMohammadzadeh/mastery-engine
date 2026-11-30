# MVP Build Spec: Domain-Agnostic AI Mastery Engine (v0.1)

The headless engine, companion REST API, and companion dashboard are implemented.
Offline tests cover
the tutoring gates and use a mock provider for the MCP learning cycle across
three domains. Signed-in provider trials, expert depth review, and the 14-day
retention study remain open.

## 1. Vision & Problem Statement

AI has transformed drafting, coding, and synthesis by removing friction—but **learning requires productive cognitive friction**. Existing chatbots fail as learning tools because they dump shallow "tutorial median" summaries, cave to sycophancy, lack persistent memory of what a learner actually understands, and leave learners afraid of *unknown unknowns* (forcing them back to entire books or 40-hour courses even when they only need targeted, production-grade depth).

**Goal:** Build a clean-room, domain-agnostic, local-first AI learning engine (v0.1) that takes any concrete learning goal (plus optional PDFs, docs, RFCs, or codebase paths), compiles an auditable prerequisite graph, enforces evidence-based learning science in deterministic code, verifies deep understanding via an isolated Rubric Grader, and tracks long-term retention via graph-native **FSRS-6**.

> **Reference Context:** We evaluated `LearnHarness` (~97k LOC, AGPL-3.0) and deliberately chose a **clean-room minimal engine (3k–6k LOC)** to fix three structural gaps: (1) unified graph-native FSRS-6 mastery state instead of disconnected flashcards, (2) hard-coded FSM pedagogical gates + isolated grading instead of prompt-only nudges, and (3) an explicit **Coverage Ledger + Depth Auditor** to guarantee auditable completeness.

---

## 2. Core Functional Requirements

### A. Domain-Agnostic Goal-to-Graph Compiler & Depth Architecture
- Accept a user goal (`title`, `domain`, `target_outcome`) and optional primary grounding sources (local PDFs, Markdown and code files, or
  public HTTPS URLs, including RFCs). Local files must reside under the configured
  source directory. For a textbook PDF, choose an explicit range such as
  `textbook.pdf#pages=220-260`. A range can cover up to 60 pages, and each source
  contributes up to 18,000 extracted characters.
- Compile a bounded **6–15 node Prerequisite DAG** (`concept_nodes`, `concept_edges`) with explicit target depth per node (`awareness`, `working`, `deep_mastery`).
- **Canonical Syllabus Anchoring:** Never generate Concept Specs solely from bare LLM weights. Ground specs in uploaded primary sources or multi-source triangulation (textbook TOCs, RFCs, postmortems, university syllabi).
- **Adversarial Depth Auditor:** Before marking a `ConceptSpec` ready (`depth_audited = 1`), run a second adversarial pass that identifies *"tutorial lies"* (happy-path oversimplifications), injects real failure modes/boundary conditions, and writes at least two distinct oral-exam probes. Run up to three node
  audits concurrently. On rejection, allow one revision informed by the audit,
  then audit again. Save successful steps so identical requests can resume
  after a failure. Publish the goal and ledger only after all nodes pass.
- **Explicit Coverage Ledger:** Populate `coverage_ledger` with three buckets:
  - `in_scope` (linked to nodes + source citations)
  - `intentionally_deferred` (explicitly excluded with rationale; user can promote into scope)
  - `untested_edge_case` (known advanced traps not yet verified)
  - Include `recommended_raw_reading` pointers (specific chapter/RFC) where raw immersion is still valuable.

### B. Hard-Coded Learning Science (Deterministic FSM)
Implement and enforce the following in application code (`contracts/fsm.py`), **never** via system prompt alone:
1. **Attempt-Before-Explain Gate (Productive Failure):** `start_node_session` locks full ConceptSpec explanations until the learner submits a non-trivial prediction/mental-model attempt (`>= 20` chars).
2. **Atomic Cognitive Load Budget:** Teaching steps deliver 1 core mental model, key invariants, 1 worked example, and one boundary condition before requiring active output. Resuming
   `start_node_session` during the unlocked teaching stage restores the lesson.
   Learner-facing study responses omit private oral-exam questions.
3. **Deterministic Hint Ladder (0–3):** Hints escalate from analogy to targeted sub-question to scaffolded
   outline. Tie guidance to the concept and use a prior misconception,
   boundary condition, or invariant when appropriate to the hint level. Reaching level 3 or revealing the answer marks `assisted = 1` and blocks mastery progression.
4. **Decoupled Non-Conversational Rubric Grader:** Grading runs in a separate call returning strict `RubricGraderOutput` JSON (`covered_invariants`, `missing_invariants`, `detected_misconceptions`, `upstream_prereq_gap_slug`, `fsrs_rating`).
5. **Prerequisite Drop-Down:** If grading detects an upstream prerequisite gap, pause the parent node (`suspended_parent_node_id`), repair the prerequisite, and return automatically. An unassisted Feynman,
   Spot-the-Flaw, or Transfer pass can close the repair on the same day while
   preserving an existing provisional timestamp. A repair pass cannot grant
   mastery.
6. **Two-Stage Delayed Mastery Lock:** Passing on Day 1 grants `provisional` only. Promotion to `mastered` requires passing a fresh, unassisted `transfer_challenge` or `spot_the_flaw` probe after a minimum **72-hour spacing gap**.

### C. Graph-Native Learner Memory (FSRS-6 + Misconceptions)
- Integrate `py-fsrs` (`fsrs>=6.0.0`) directly onto `learner_node_state` rows in SQLite (`db/schema.sql`).
- Persist `fsrs_stability`, `fsrs_difficulty`, `fsrs_due_at`, `fsrs_card_json`, `mastery_probability`, and structured `misconception_logs`. Normalize injected, timezone-aware
  timestamps to UTC. Count an FSRS lapse only when a card already in the
  Review state receives an Again rating.
- Generate **interleaved daily review queues** mixing due or decaying nodes with an eligible adjacent concept when one
  is available. Include unresolved misconceptions with review items and in
  the grading context.

### D. Zero-API-Key Consumer Subscription Support
- **FastMCP transport (`fastmcp>=4.0`):** Expose the tools in
  [the MCP contract](../contracts/mcp_tools.json), including `list_goals` and
  `get_goal_graph` for discovery across chats. Support local stdio and loopback
  Streamable HTTP. Verify the full learning cycle with a compatible consumer client
  and subscription during live acceptance. Hosted clients require a reachable,
  authenticated deployment.
- **Local provider adapters:** Use a separately authenticated Claude Code or
  Gemini CLI subprocess for compilation, depth auditing, and isolated grading.
  Run each call in an empty temporary directory. Request structured output
  from Claude and extract the JSON object from Gemini or API text before strict
  validation. Check CLI access with `--check-provider`; account eligibility and
  non-interactive authentication require live verification. Gemini CLI and
  Antigravity CLI are distinct, and this adapter invokes `gemini`.
- **Consent and billing:** Keep paid API mode opt-in. Record provider-specific
  consent in `provider_consent` before multi-call goal creation or coverage
  promotion. Grant or revoke compilation consent with `--allow-compilation`
  or `--disallow-compilation`.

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
- `db/schema.sql` — SQLite schema for tutoring state, evidence, provider consent, and compilation checkpoints.
- `contracts/schemas.py` — Pydantic v2 contracts (`ConceptSpec`, `CoverageLedgerEntry`, `AuditedSpec`, `RubricGraderOutput`).
- `contracts/fsm.py` — Deterministic Tutoring FSM with runnable self-tests.
- `contracts/mcp_tools.json` — MCP server tool definitions.
- `evals/adversarial_eval_rubric.md` — 5 mandatory adversarial pass/fail evals.

**Stack:** Python 3.12+, FastAPI, Pydantic v2, SQLite WAL mode (Python `sqlite3`), `fsrs>=6.0.0`, `fastmcp>=4.0.0`, `pytest`. Companion UI (Milestone 3): Next.js + React Flow.

---

## 5. Phased Implementation Milestones (AI-Agent Execution Plan)

### Milestone 1: Persistence, FSRS-6 Service & Deterministic FSM (Days 1–2)
- [x] Implement SQLite repository layer executing `db/schema.sql` with injected UTC clock support.
- [x] Wrap `contracts/fsm.py` in a `TutoringService` enforcing all pedagogical gates and persisting `verification_attempts` + `misconception_logs`.
- [x] Integrate `py-fsrs` (FSRS-6) Scheduler updating `learner_node_state` on every graded attempt and computing interleaved due queues.
- [x] Implement FastMCP server exposing all nine tools in `contracts/mcp_tools.json`.
- [x] Unit test suite passing 100% offline (`pytest`, `ruff`, `mypy`).

### Milestone 2: Compiler, Depth Auditor, Provider Adapters & Adversarial Evals (Days 3–5)
- [x] Implement pluggable LLM adapter interface with (a) `ClaudeCLIDelegationAdapter` / `GeminiCLIDelegationAdapter`, (b) mock test adapter, and (c) optional API adapter with strict billing isolation.
- [x] Implement local source ingestion (Markdown, PDF text extraction, local code files, URL fetch) for canonical grounding.
- [x] Implement `GoalCompilerService` (DAG + Coverage Ledger) and adversarial `DepthAuditorService`.
- [x] Implement isolated `RubricGraderService` validating strict `RubricGraderOutput` JSON.
- [x] Exercise the headless workflow in offline MCP integration tests with a mock provider across Software Engineering, Economics, and General Systems.
- [ ] Verify signed-in, non-interactive CLI access and complete the five adversarial evaluations in [the evaluation rubric](../evals/adversarial_eval_rubric.md), including live grader trials and human depth scoring.

### Milestone 3: Companion Mind Map Web UI (Days 6–9)

The dashboard and headless engine can be tested together. Live adversarial
evaluations remain part of v0.1 acceptance.

- [x] Expose clean FastAPI REST endpoints backing the companion dashboard.
- [x] Build the companion Next.js and React Flow UI with:
  - Interactive prerequisite graph color-coded by status (`locked`, `available`, `in_progress`, `provisional`, `mastered`, `decaying`).
  - Gated Concept Spec drawer with source citations and tutorial-lie callouts during the unlocked teaching stage.
  - Interactive Coverage Ledger view with one-click promotion of `intentionally_deferred` topics into scope.
  - Daily interleaved FSRS-6 review queue and an MCP setup guide.
  - Goal creation and a study drawer that uses the same prediction, hint, and grading gates as MCP.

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
