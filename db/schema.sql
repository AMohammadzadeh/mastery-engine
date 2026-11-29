-- Mastery Engine v0.1 Relational Schema (SQLite 3.40+ / PostgreSQL-portable)
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

-- 1. Learning Goals
CREATE TABLE IF NOT EXISTS goals (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    domain TEXT NOT NULL,                       -- e.g., 'software_engineering', 'economics', 'general'
    target_outcome TEXT NOT NULL,               -- concrete real-world capability the user wants
    status TEXT NOT NULL DEFAULT 'scoping'
        CHECK (status IN ('scoping', 'active', 'completed', 'archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 2. Grounding Sources (PDFs, URLs, RFCs, local repo files, canonical outlines)
CREATE TABLE IF NOT EXISTS grounding_sources (
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    source_type TEXT NOT NULL
        CHECK (source_type IN ('local_file', 'pdf', 'url', 'rfc', 'codebase', 'canonical_syllabus')),
    title TEXT NOT NULL,
    uri_or_path TEXT NOT NULL,
    authority_tier TEXT NOT NULL DEFAULT 'primary'
        CHECK (authority_tier IN ('primary', 'canonical_text', 'postmortem', 'secondary')),
    content_hash TEXT,
    extracted_summary TEXT,
    created_at TEXT NOT NULL
);

-- 3. Prerequisite Knowledge Graph: Concept Nodes
CREATE TABLE IF NOT EXISTS concept_nodes (
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    target_depth TEXT NOT NULL
        CHECK (target_depth IN ('awareness', 'working', 'deep_mastery')),
    order_index INTEGER NOT NULL DEFAULT 0,
    estimated_minutes INTEGER NOT NULL DEFAULT 20,
    created_at TEXT NOT NULL,
    UNIQUE (goal_id, slug)
);

-- 4. Prerequisite Knowledge Graph: Directed Edges (prerequisite -> dependent)
CREATE TABLE IF NOT EXISTS concept_edges (
    goal_id TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    prerequisite_node_id TEXT NOT NULL REFERENCES concept_nodes(id) ON DELETE CASCADE,
    dependent_node_id TEXT NOT NULL REFERENCES concept_nodes(id) ON DELETE CASCADE,
    relationship TEXT NOT NULL DEFAULT 'requires'
        CHECK (relationship IN ('requires', 'reinforces', 'contrasts_with')),
    PRIMARY KEY (prerequisite_node_id, dependent_node_id),
    CHECK (prerequisite_node_id != dependent_node_id)
);

-- 5. Depth-Audited Concept Specs (1:1 with concept_nodes, versioned on audit)
CREATE TABLE IF NOT EXISTS concept_specs (
    id TEXT PRIMARY KEY,
    node_id TEXT NOT NULL UNIQUE REFERENCES concept_nodes(id) ON DELETE CASCADE,
    core_mental_model TEXT NOT NULL,
    invariants_json TEXT NOT NULL,              -- JSON array of non-negotiable invariants
    tutorial_lies_json TEXT NOT NULL,           -- JSON array of oversimplifications & traps
    boundary_conditions_json TEXT NOT NULL,     -- JSON array of failure modes / edge cases
    worked_example TEXT NOT NULL,
    oral_exam_questions_json TEXT NOT NULL,     -- JSON array of staff/expert-level attack probes
    source_citations_json TEXT NOT NULL,        -- JSON array linking claims to grounding_sources
    depth_audited INTEGER NOT NULL DEFAULT 0 CHECK (depth_audited IN (0, 1)),
    depth_audit_notes TEXT,
    updated_at TEXT NOT NULL
);

-- 6. Auditable Coverage Ledger (Turns unknown unknowns into explicit user choices)
CREATE TABLE IF NOT EXISTS coverage_ledger (
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    topic_title TEXT NOT NULL,
    bucket TEXT NOT NULL
        CHECK (bucket IN ('in_scope', 'intentionally_deferred', 'untested_edge_case')),
    linked_node_id TEXT REFERENCES concept_nodes(id) ON DELETE SET NULL,
    rationale TEXT NOT NULL,                    -- Why included, why deferred, or what edge case remains
    recommended_raw_reading TEXT,               -- Optional exact chapter/RFC worth reading raw
    source_citations_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 7. Graph-Native Learner Mastery & FSRS-6 State (1:1 per user + concept_node)
CREATE TABLE IF NOT EXISTS learner_node_state (
    user_id TEXT NOT NULL DEFAULT 'local_user',
    node_id TEXT NOT NULL REFERENCES concept_nodes(id) ON DELETE CASCADE,
    mastery_status TEXT NOT NULL DEFAULT 'locked'
        CHECK (mastery_status IN ('locked', 'available', 'in_progress', 'provisional', 'mastered', 'decaying')),
    fsm_stage TEXT NOT NULL DEFAULT 'diagnose'
        CHECK (fsm_stage IN (
            'diagnose',
            'predict_attempt',
            'teach_atomic',
            'verify_probe',
            'remediate',
            'prereq_dropdown',
            'provisional_wait',
            'mastered_review'
        )),
    -- Mastery & pedagogical gate counters
    mastery_probability REAL NOT NULL DEFAULT 0.10 CHECK (mastery_probability >= 0.0 AND mastery_probability <= 1.0),
    attempt_count_current_stage INTEGER NOT NULL DEFAULT 0,
    hint_level_current_probe INTEGER NOT NULL DEFAULT 0 CHECK (hint_level_current_probe >= 0 AND hint_level_current_probe <= 3),
    explanation_unlocked INTEGER NOT NULL DEFAULT 0 CHECK (explanation_unlocked IN (0, 1)),
    provisional_passed_at TEXT,                 -- ISO-8601 UTC timestamp; Mastered requires >= 72h spacing
    mastered_at TEXT,
    suspended_parent_node_id TEXT REFERENCES concept_nodes(id) ON DELETE SET NULL,
    -- FSRS-6 Native Memory State
    fsrs_stability REAL,
    fsrs_difficulty REAL,
    fsrs_due_at TEXT,                           -- ISO-8601 UTC timestamp
    fsrs_last_review_at TEXT,
    fsrs_card_json TEXT,                        -- Serialized py-fsrs Card.to_dict() payload
    review_count INTEGER NOT NULL DEFAULT 0,
    lapse_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, node_id)
);

-- 8. Attempts & Graded Verification History (Immutable Audit Log)
CREATE TABLE IF NOT EXISTS verification_attempts (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local_user',
    node_id TEXT NOT NULL REFERENCES concept_nodes(id) ON DELETE CASCADE,
    primitive_type TEXT NOT NULL
        CHECK (primitive_type IN ('diagnostic_triage', 'predict_before_explain', 'feynman_probe', 'spot_the_flaw', 'transfer_challenge')),
    probe_prompt TEXT NOT NULL,
    user_response TEXT NOT NULL,
    hint_level_used INTEGER NOT NULL DEFAULT 0 CHECK (hint_level_used >= 0 AND hint_level_used <= 3),
    answer_revealed INTEGER NOT NULL DEFAULT 0 CHECK (answer_revealed IN (0, 1)),
    -- Decoupled Rubric Grader fields
    grader_model TEXT,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    assisted INTEGER NOT NULL DEFAULT 0 CHECK (assisted IN (0, 1)),
    fsrs_rating INTEGER CHECK (fsrs_rating IN (1, 2, 3, 4)), -- 1=Again, 2=Hard, 3=Good, 4=Easy
    covered_invariants_json TEXT NOT NULL DEFAULT '[]',
    missing_invariants_json TEXT NOT NULL DEFAULT '[]',
    grader_rationale TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- 9. Persistent Misconception Log
CREATE TABLE IF NOT EXISTS misconception_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local_user',
    node_id TEXT NOT NULL REFERENCES concept_nodes(id) ON DELETE CASCADE,
    attempt_id TEXT REFERENCES verification_attempts(id) ON DELETE SET NULL,
    misconception_summary TEXT NOT NULL,
    violated_invariant TEXT,
    upstream_prereq_node_id TEXT REFERENCES concept_nodes(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'resolved')),
    detected_at TEXT NOT NULL,
    resolved_at TEXT
);

-- 10. Provider Quota & Background-Worker Consent (Subscription Safety)
CREATE TABLE IF NOT EXISTS provider_consent (
    provider_id TEXT PRIMARY KEY,               -- e.g., 'mcp_client', 'claude_cli', 'gemini_cli', 'chatgpt_oauth'
    auth_mode TEXT NOT NULL CHECK (auth_mode IN ('mcp_host', 'cli_delegation', 'local_oauth', 'api_key')),
    allow_background_workers INTEGER NOT NULL DEFAULT 0 CHECK (allow_background_workers IN (0, 1)),
    never_fallback_to_paid_api INTEGER NOT NULL DEFAULT 1 CHECK (never_fallback_to_paid_api IN (1)),
    updated_at TEXT NOT NULL
);

-- Helpful Indexes for Fast Review Queue & Graph Traversal
CREATE INDEX IF NOT EXISTS idx_concept_nodes_goal ON concept_nodes(goal_id, order_index);
CREATE INDEX IF NOT EXISTS idx_learner_state_due ON learner_node_state(user_id, fsrs_due_at);
CREATE INDEX IF NOT EXISTS idx_learner_state_status ON learner_node_state(user_id, mastery_status);
CREATE INDEX IF NOT EXISTS idx_misconceptions_active ON misconception_logs(user_id, node_id, status);
CREATE INDEX IF NOT EXISTS idx_attempts_node ON verification_attempts(user_id, node_id, created_at);

-- Successful compilation steps are reusable after a later audit fails.
CREATE TABLE IF NOT EXISTS compilation_checkpoints (
    digest TEXT PRIMARY KEY,
    output_json TEXT NOT NULL
);
