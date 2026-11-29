"""Strict Pydantic v2 data contracts for Mastery Engine.

All LLM outputs (Compiler, Depth Auditor, Verification Generator, and Isolated Rubric Grader)
must validate against these schemas before mutating state.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TargetDepth(str, Enum):
    AWARENESS = "awareness"
    WORKING = "working"
    DEEP_MASTERY = "deep_mastery"


class MasteryStatus(str, Enum):
    LOCKED = "locked"
    AVAILABLE = "available"
    IN_PROGRESS = "in_progress"
    PROVISIONAL = "provisional"
    MASTERED = "mastered"
    DECAYING = "decaying"


class FSMStage(str, Enum):
    DIAGNOSE = "diagnose"
    PREDICT_ATTEMPT = "predict_attempt"
    TEACH_ATOMIC = "teach_atomic"
    VERIFY_PROBE = "verify_probe"
    REMEDIATE = "remediate"
    PREREQ_DROPDOWN = "prereq_dropdown"
    PROVISIONAL_WAIT = "provisional_wait"
    MASTERED_REVIEW = "mastered_review"


class VerificationPrimitive(str, Enum):
    DIAGNOSTIC_TRIAGE = "diagnostic_triage"
    PREDICT_BEFORE_EXPLAIN = "predict_before_explain"
    FEYNMAN_PROBE = "feynman_probe"
    SPOT_THE_FLAW = "spot_the_flaw"
    TRANSFER_CHALLENGE = "transfer_challenge"


class CoverageBucket(str, Enum):
    IN_SCOPE = "in_scope"
    INTENTIONALLY_DEFERRED = "intentionally_deferred"
    UNTESTED_EDGE_CASE = "untested_edge_case"


class SourceCitation(BaseModel):
    source_title: str = Field(..., min_length=2)
    location: str = Field(..., description="Chapter, section, RFC clause, file path, or URL anchor.")
    claim_supported: str = Field(..., min_length=5)


class StudySpec(BaseModel):
    """Learner-facing fields of a depth-audited concept."""

    node_slug: str = Field(..., pattern=r"^[a-z0-9-]+$")
    title: str = Field(..., min_length=3)
    target_depth: TargetDepth
    core_mental_model: str = Field(
        ...,
        min_length=40,
        description="Concise first-principles mental model; must fit atomic cognitive-load budget.",
    )
    invariants: list[str] = Field(
        ...,
        min_length=2,
        max_length=6,
        description="Non-negotiable principles that must hold for true understanding.",
    )
    tutorial_lies: list[str] = Field(
        ...,
        min_length=1,
        description="Common oversimplifications taught in blogs/tutorials that break in practice.",
    )
    boundary_conditions: list[str] = Field(
        ...,
        min_length=1,
        description="Failure modes, edge cases, or assumptions whose violation breaks the model.",
    )
    worked_example: str = Field(..., min_length=40)
    source_citations: list[SourceCitation] = Field(..., min_length=1)


class ConceptSpec(StudySpec):
    """Full specification including private exam probes."""

    oral_exam_questions: list[str] = Field(
        ...,
        min_length=2,
        description="Adversarial probes an expert would ask to expose shallow understanding.",
    )


class CoverageLedgerEntry(BaseModel):
    topic_title: str = Field(..., min_length=3)
    bucket: CoverageBucket
    linked_node_slug: str | None = None
    rationale: str = Field(
        ...,
        min_length=15,
        description="Explicit reason why this subtopic is in scope, deferred, or untested.",
    )
    recommended_raw_reading: str | None = Field(
        default=None,
        description="Specific chapter, paper, or RFC section worth reading raw for frontier depth.",
    )


class DepthAuditReport(BaseModel):
    """Output of the adversarial Depth Auditor pass prior to unlocking a ConceptSpec."""

    node_slug: str
    passed_depth_bar: bool
    detected_tutorial_lies: list[str] = Field(default_factory=list)
    missing_boundary_conditions: list[str] = Field(default_factory=list)
    injected_attack_probes: list[str] = Field(default_factory=list)
    revision_instructions: str | None = None


class RubricGraderOutput(BaseModel):
    """Strict output contract for the isolated, non-conversational Rubric Grader."""

    model_config = ConfigDict(strict=True, extra="forbid")

    passed: bool
    fsrs_rating: Literal[1, 2, 3, 4] = Field(
        ...,
        description="1=Again (failed/blanked), 2=Hard (major struggle), 3=Good (solid), 4=Easy (fluent transfer).",
    )
    covered_invariants: list[str] = Field(default_factory=list)
    missing_invariants: list[str] = Field(default_factory=list)
    detected_misconceptions: list[str] = Field(default_factory=list)
    upstream_prereq_gap_slug: str | None = Field(
        default=None,
        description="If failure stems from a broken prerequisite node, return its slug to trigger dropdown.",
    )
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str = Field(
        ...,
        min_length=20,
        description="Objective, non-sycophantic justification referencing specific invariants.",
    )
    next_remediation_focus: str | None = None
    resolved_misconceptions: list[str] = Field(default_factory=list)


class FSRSMemorySnapshot(BaseModel):
    stability: float | None = None
    difficulty: float | None = None
    due_at: datetime | None = None
    last_review_at: datetime | None = None
    retrievability: float | None = Field(default=None, ge=0.0, le=1.0)


class AtomicLesson(BaseModel):
    core_mental_model: str
    invariants: list[str]
    worked_example: str
    boundary_condition: str


class SessionView(BaseModel):
    node_id: str
    stage: FSMStage
    mastery_status: MasteryStatus
    prediction_prompt: str | None = None
    repair_node_id: str | None = None
    lesson: AtomicLesson | None = None


class Hint(BaseModel):
    level: int
    guidance: str
    assisted: bool


class GradedAttempt(BaseModel):
    attempt_id: str
    mastery_status: MasteryStatus
    reason: str
    assisted: bool
    resumed_node_id: str | None = None


class ReviewItem(BaseModel):
    node_id: str
    title: str
    due_at: datetime | None
    adjacent: bool
    active_misconceptions: list[str]


class GoalRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    target_outcome: str = Field(min_length=5, max_length=2000)
    domain: str = Field(min_length=2, max_length=100)


class CurriculumNode(BaseModel):
    spec: ConceptSpec
    prerequisites: list[str] = Field(default_factory=list)


class CurriculumDraft(BaseModel):
    nodes: list[CurriculumNode] = Field(min_length=6, max_length=15)
    coverage: list[CoverageLedgerEntry] = Field(min_length=5, max_length=80)


class AuditedSpec(BaseModel):
    passed: bool
    spec: ConceptSpec
    audit_notes: str = Field(min_length=20)


class GroundingPlan(BaseModel):
    urls: list[str] = Field(min_length=2, max_length=4)


class CoverageItem(CoverageLedgerEntry):
    id: str
    node_id: str | None = None
    source_citations: list[SourceCitation] = Field(default_factory=list)


class GoalSummary(GoalRequest):
    id: str


class GoalNode(BaseModel):
    id: str
    slug: str
    title: str
    target_depth: TargetDepth
    mastery_status: MasteryStatus
    prerequisites: list[str]
