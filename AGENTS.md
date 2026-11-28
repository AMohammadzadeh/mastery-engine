# AGENTS.md — Engineering & Pedagogical Guardrails

This repository is designed to be built primarily by AI coding agents under human architectural review. Read `ARCHITECTURE.md`, `db/schema.sql`, and `contracts/` before writing implementation code.

## Non-Negotiable Architectural Invariants

1. **Never move pedagogical enforcement into system prompts alone.**
   - Attempt-Before-Explain, Hint Ladder ceilings, and the `Provisional -> Mastered` spacing lock MUST be enforced in Python code (`contracts/fsm.py` and service layer) and persisted in SQLite.
   - An API endpoint or MCP tool MUST reject requests to unlock full explanations if `attempt_count == 0` for the active node stage.

2. **Never let the conversational Tutor grade the user.**
   - Tutoring hints and Rubric Grading MUST remain separate calls with separate prompt templates.
   - The Rubric Grader must return strictly validated `RubricGraderOutput` JSON (`contracts/schemas.py`). If JSON validation fails, retry once with schema error feedback; never fall back to "pass".

3. **Keep FSRS-6 and Misconceptions graph-native.**
   - Do NOT create a disconnected flashcard subsystem. Every `concept_nodes` row has a corresponding `learner_node_state` row storing FSRS-6 parameters (`difficulty`, `stability`, `due_at`, `fsrs_state`), BKT/mastery probability, `mastery_status`, and `misconception_logs`.

4. **Preserve Depth Auditability.**
   - Every compiled `ConceptSpec` MUST include non-empty `invariants`, `tutorial_lies` (common oversimplifications/traps), `boundary_conditions`, and `source_citations`.
   - Every compiled `Goal` MUST generate a `CoverageLedger` containing explicit `intentionally_deferred` entries with reasons so the learner can audit what was omitted.

5. **Respect Subscription Isolation & Quota Consent.**
   - Subscription-backed provider adapters (OAuth or CLI delegation) MUST NEVER silently fall back to paid API keys.
   - Background workers (`curriculum_scout`, `depth_auditor`, `source_indexer`) MUST check `provider_consent` before firing multi-call background runs.

## Code Quality & Scope Rules

- **Headless first:** Do not build UI components until Milestone 1 and Milestone 2 pass all unit tests and adversarial evals in `evals/adversarial_eval_rubric.md`.
- **Keep the codebase small and modular:** Target 3k–6k LOC for v0.1. Avoid heavy frameworks or unnecessary abstractions (no Neo4j, no microservices, no ORM magic that hides SQL migrations).
- **Strict typing:** Use Pydantic v2 models for all boundary contracts (`contracts/schemas.py`) and run `ruff check`, `mypy`, and `pytest` after every change.
- **Deterministic tests:** Unit tests for the FSM, SQLite repository, and FSRS-6 transitions must run offline with mocked LLM adapters and deterministic clocks (`now: datetime` injected, never raw `datetime.now()` inside core logic).
