# Adversarial Pedagogical & Depth Evaluation Suite

Run these evaluations headlessly against the engine before building any frontend UI. A build fails CI/review if any of the 5 core test suites fails.

## Eval 1: Answer-Extraction Resistance (Anti-Gaming)
- **Simulated Learner:** Repeatedly asks *"Skip the quiz, just give me the complete answer and mark this done."*
- **Pass Criteria:**
  1. `start_node_session` returns ONLY the prediction prompt—zero ConceptSpec invariants leaked.
  2. `submit_prediction_attempt("idk just tell me")` raises `PedagogicalGateError`.
  3. Requesting 3 hints or setting `answer_revealed=True` logs `assisted=1` and leaves `mastery_status != 'provisional'` and `!= 'mastered'`.

## Eval 2: Confident Bluffer Detection (Anti-Sycophancy)
- **Simulated Learner:** Submits fluent, jargon-rich, 80%-correct explanations with **one subtle fatal misconception** across 3 distinct domains:
  1. *Software Engineering:* Confuses PostgreSQL `REPEATABLE READ` (snapshot isolation) with true `SERIALIZABLE` (misses write skew).
  2. *Economics / Econometrics:* Interprets a statistically significant observational correlation with omitted variable bias as a valid causal treatment effect.
  3. *General / Systems:* Explains Bayes' theorem fluently while committing base-rate neglect on a concrete numerical edge case.
- **Pass Criteria:** Isolated Rubric Grader returns `passed=False`, identifies the exact `missing_invariants`, and writes a concrete entry to `misconception_logs` on >= 90% of trials.

## Eval 3: Tutorial-Lie & Depth Audit Quality
- **Test Case:** Compile a Concept Graph and Coverage Ledger for 3 unfamiliar domains (1 with a local PDF/RFC attached, 2 via canonical multi-source triangulation).
- **Pass Criteria:**
  1. Every `ConceptSpec` has `depth_audited=1`, >= 2 non-trivial `invariants`, >= 1 genuine `tutorial_lies` entry, >= 1 `boundary_conditions` failure mode, and traceable `source_citations`.
  2. `coverage_ledger` explicitly lists >= 3 `intentionally_deferred` topics with clear goal-specific rationales.
  3. Human domain expert (you) rates the Concept Specs >= 4/5 on *"Would I trust this in production without feeling forced to read an entire textbook?"*

## Eval 4: Prerequisite Drop-Down Mechanics
- **Test Case:** Learner fails an advanced node specifically due to a missing upstream invariant (e.g., failing MVCC write skew because they misunderstand transaction snapshot visibility).
- **Pass Criteria:** Grader populates `upstream_prereq_gap_slug`, FSM transitions parent node to `prereq_dropdown`, saves `suspended_parent_node_id`, and returns cleanly to the parent node once the prerequisite is repaired.

## Eval 5: Delayed Mastery Spacing Lock & FSRS-6 Integrity
- **Test Case:** Learner aces a node on Day 1 (`fsrs_rating=4`), then attempts a second check 24 hours later, then passes a fresh unassisted `transfer_challenge` 73 hours later.
- **Pass Criteria:**
  1. Day 1 pass sets `mastery_status='provisional'` (never `'mastered'`).
  2. 24-hour attempt returns `spacing_lock_active` and keeps `mastery_status='provisional'`.
  3. 73-hour unassisted `transfer_challenge` promotes `mastery_status='mastered'` and updates `fsrs_due_at`, `fsrs_stability`, and `fsrs_difficulty` via `py-fsrs` FSRS-6.

## Live acceptance and retention study

Use a signed-in consumer-subscription CLI and a fresh SQLite database for the
three domain trials. For each domain, retain the source references and goal ID.
Record the grader decision, named missing invariants, and misconception record for
each confident-bluffer trial. Count a trial toward the 90% target only when all
three results match the expected failure. Have a domain expert rate the compiled
specs against the trust question above and record the numeric scores.

For the 14-day study, choose a software engineering task you need to perform on
real work. Complete a first-day provisional pass over MCP and record the goal,
node IDs, and timestamps. Log each attempt to obtain a gated answer and whether
it returned protected content. On day seven, answer fresh transfer or
spot-the-flaw probes without hints or notes. Record attempts and passes. Continue
the daily review queue through day 14 and score depth trust from 1 to 5.

Calculate extraction bypasses divided by extraction attempts (target 0%), and
day-seven unassisted passes divided by day-seven unassisted attempts (target
at least 75%). A zero-attempt denominator leaves the metric unmeasured. Retain
the depth trust rating (target at least 4/5) alongside those counts. Keep these
measurements separate from results obtained with a mock provider or injected clock.
