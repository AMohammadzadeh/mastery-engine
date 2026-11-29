# Architecture: Domain-Agnostic AI Mastery Engine

## 1. Problem Statement

General AI chatbots fail as learning tools for three structural reasons:
1. **Cognitive offloading:** Chatbots optimize for instant, frictionless answers, stripping out the productive struggle required for long-term memory encoding.
2. **Stateless sycophancy:** Without persistent learner state and decoupled grading, models forget misconceptions across sessions and pass half-right explanations.
3. **The Tutorial Median (Epistemic Incompleteness):** Unanchored LLMs smooth over edge cases and subtleties, leaving learners afraid of *unknown unknowns* and forced back to full textbooks.

Mastery Engine solves all three by decoupling **Domain Compilation**, **Depth Auditing**, **Learner Memory**, and **Deterministic Tutoring** outside the chat context window.

---

## 2. Four Decoupled Core Modules

### Module A: Goal-to-Graph Compiler & Depth Auditor (Domain Model)
- **Inputs:** A concrete learning goal (e.g., *"Understand PostgreSQL MVCC and isolation anomalies deeply enough to prevent double-spend bugs"* or *"Master central bank monetary transmission mechanisms"*) + optional primary sources (local PDFs, Markdown docs, RFCs, URLs, or repository paths).
- **Bounded Prerequisite DAG:** Compiles 6–15 atomic `concept_nodes` and directed `concept_edges` scoped tightly to the user's goal, assigning each node a target depth (`awareness`, `working`, `deep_mastery`).
- **Canonical Syllabus Anchoring:** Never compiles purely from model weights. Grounds concept specs in user-provided primary sources or multi-source triangulation (canonical textbooks, RFCs, university syllabi, postmortems).
- **Coverage Ledger:** Explicitly categorizes every candidate subtopic into:
  - `in_scope` (with target depth and source citations)
  - `intentionally_deferred` (excluded with an explicit rationale; user can pull it into scope with one click)
  - `untested_edge_case` (known failure modes not yet stress-tested)
- **Adversarial Depth Auditor:** A dedicated second pass over every generated `ConceptSpec` that identifies "tutorial lies" (oversimplifications that break under real constraints), injects real failure modes/counterexamples, and drafts oral-exam-grade probes.

### Module B: Graph-Native Learner State (Student Model)
- Stored relationally in SQLite (`db/schema.sql`), never inside prompt history.
- Tracks per `(user_id, concept_node_id)`:
  - **Mastery Lifecycle:** `locked` -> `available` -> `in_progress` -> `provisional` -> `mastered` (or `decaying` when FSRS retrievability drops below target retention, default `0.90`).
  - **FSRS-6 Scheduling State:** Persists full `py-fsrs` (`fsrs>=6.0.0`) card state (`stability`, `difficulty`, `due_at`, `last_review_at`, `step`, `fsrs_state_json`) directly on each concept node.
  - **Misconception Memory:** Structured `misconception_logs` table capturing exact false mental models observed during grading, automatically injected into future probes until resolved.

### Module C: Domain-Agnostic Verification Engine
Four reusable **Assessment Primitives** operate on any domain's `ConceptSpec`:
1. `diagnostic_triage`: 3–5 adaptive probes before teaching begins to skip already-mastered prerequisites and surface hidden gaps.
2. `feynman_probe`: Learner explains the mechanism and invariants in their own words without notes.
3. `spot_the_flaw`: Fault injection—presents a subtly broken artifact (flawed code, invalid causal claim, broken proof, flawed legal/policy argument) and asks what breaks and why.
4. `transfer_challenge`: Unfamiliar scenario or shifted constraint outside the teaching example; mandatory for `provisional -> mastered` promotion.

### Module D: Deterministic Tutoring FSM & Split Rubric Grader
State transitions live in `contracts/fsm.py`, never in LLM discretion:

```text
DIAGNOSE
   │
   ▼
PREDICT_ATTEMPT  ◄── [Hard Gate: Explanation locked until non-trivial user attempt logged]
   │
   ▼
TEACH_ATOMIC     ◄── [Atomic Budget: 1 core invariant, 1 worked example, 1 boundary condition]
   │
   ▼
VERIFY_PROBE     ◄── [Tracked Hint Ladder 0..3; requesting answer flags attempt as Assisted]
   │
   ▼
RUBRIC_GRADE     ◄── [Isolated non-conversational Judge LLM -> strict RubricGraderOutput JSON]
   │
   ├── Prerequisite gap detected ──► PREREQ_DROPDOWN (pause current node, repair upstream node)
   ├── Failed / Assisted         ──► REMEDIATE (log misconception, schedule short retry)
   └── Passed (Day 1)            ──► PROVISIONAL (schedule FSRS-6 spacing gap >= 72h)
                                          │
                                          ▼ (After >= 72h, fresh unassisted Transfer/Spot-the-Flaw pass)
                                     MASTERED (FSRS-6 maintenance queue, interleaved reviews)
```

---

## 3. Zero-API-Key Subscription Architecture

To let users leverage their existing ChatGPT, Claude, or Gemini subscriptions without paying separate API bills—while respecting late-2026 provider policies—Mastery Engine supports two clean local-first integration modes sharing the exact same Python core:

### Mode 1: MCP Server Mode (Fastest Multi-Subscription Path — Ship in v0.1)
- Run Mastery Engine as a local or personal remote **FastMCP (`fastmcp>=4.0`) server**.
- Users connect the MCP server inside their existing **ChatGPT**, **Claude**, or **Gemini** app.
- The user's assistant calls MCP tools (`start_node`, `submit_attempt`, `request_hint`, `get_unlocked_explanation`, `submit_rubric_grade`, `get_due_reviews`).
- Server-side code physically enforces the Attempt-Before-Explain gate, Hint Ladder, and 72-hour Provisional-to-Mastered lock regardless of what the user says in chat.

### Mode 2: Local-First Provider Adapter Layer (Desktop / Local Web App — Milestone 4)
Following the local-first isolation pattern validated by LearnHarness:
- **External CLI Delegation:** Invoke the user's locally authenticated `claude` (Claude Code CLI) or `gemini` (Gemini CLI) subprocesses for structured completions while Mastery Engine retains full control of state, tools, and history.
- **Localhost OAuth / Device Code:** Optional local-only browser OAuth (`127.0.0.1` callback) for providers that permit local client auth, storing tokens strictly in OS keychain / local credential store.
- **Strict Billing Isolation & Consent:** Subscription adapters never silently fall back to paid API keys; multi-call background tasks (like Depth Auditing) require explicit consent recorded in `provider_consent`.

---

## 4. Storage & Tech Stack

- **Core Runtime:** Python 3.12+, FastAPI, Pydantic v2, `fsrs` (FSRS-6), `fastmcp` (v4+).
- **Database:** SQLite in WAL mode (Python `sqlite3`) for zero-friction local-first setup; schema uses standard ANSI SQL types so migrating to PostgreSQL later is trivial.
- **Companion UI (Milestone 3):** Next.js + React Flow displaying the interactive prerequisite graph color-coded by mastery/decay state, inspectable Coverage Ledger, and daily interleaved FSRS review queue.
