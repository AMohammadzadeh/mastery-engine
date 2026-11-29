"""Deterministic Pedagogical Finite State Machine (FSM) for Mastery Engine.

Enforces cognitive-science invariants in code so neither user nudging nor LLM sycophancy
can bypass productive struggle, hint tracking, or delayed unassisted mastery verification.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final

from contracts.schemas import (
    FSMStage,
    MasteryStatus,
    RubricGraderOutput,
    VerificationPrimitive,
)

# Minimum spacing delay before a Provisional node can be promoted to Mastered.
MIN_MASTERY_SPACING_HOURS: Final[int] = 72
MAX_HINT_LEVEL: Final[int] = 3
MIN_ATTEMPT_CHARS: Final[int] = 20


class PedagogicalGateError(Exception):
    """Raised when a client or LLM attempts to bypass a learning-science gate."""


@dataclass
class NodeSessionState:
    node_id: str
    mastery_status: MasteryStatus = MasteryStatus.AVAILABLE
    fsm_stage: FSMStage = FSMStage.PREDICT_ATTEMPT
    attempt_count_current_stage: int = 0
    hint_level_current_probe: int = 0
    explanation_unlocked: bool = False
    provisional_passed_at: datetime | None = None
    mastered_at: datetime | None = None
    suspended_parent_node_id: str | None = None
    active_misconceptions: list[str] = field(default_factory=list)


class TutoringFSM:
    """Pure, deterministic state machine. Inject `now` explicitly for testable time control."""

    @staticmethod
    def submit_prediction_attempt(state: NodeSessionState, user_response: str) -> NodeSessionState:
        """Gate 1: Attempt-Before-Explain (Productive Failure).

        Refuses trivial/empty attempts ("idk", "tell me") so the learner must formulate
        a concrete prediction or mental model before the atomic explanation unlocks.
        """
        if state.fsm_stage != FSMStage.PREDICT_ATTEMPT:
            raise PedagogicalGateError(
                f"Prediction attempt only valid in stage '{FSMStage.PREDICT_ATTEMPT.value}', "
                f"current stage is '{state.fsm_stage.value}'."
            )

        cleaned = user_response.strip()
        if len(cleaned) < MIN_ATTEMPT_CHARS:
            raise PedagogicalGateError(
                f"Attempt too short ({len(cleaned)} chars). Require at least {MIN_ATTEMPT_CHARS} "
                "characters of genuine reasoning before unlocking the explanation."
            )

        normalized = " ".join(re.findall(r"[\w']+", cleaned.casefold()))
        bypass_request = (
            r"(?:skip (?:the )?(?:quiz|question|prediction|attempt)"
            r"|(?:tell|give|show) me (?:the )?(?:(?:full|complete) )?(?:answer|solution|explanation)"
            r"|mark (?:this|it) (?:as )?done|idk|i don't know)"
        )
        if re.fullmatch(rf"(?:(?:please |and |just )*{bypass_request} *)+", normalized):
            raise PedagogicalGateError("Submit a prediction with your reasoning before continuing.")

        if state.mastery_status == MasteryStatus.AVAILABLE:
            state.mastery_status = MasteryStatus.IN_PROGRESS
        state.attempt_count_current_stage += 1
        state.explanation_unlocked = True
        state.fsm_stage = FSMStage.TEACH_ATOMIC
        return state

    @staticmethod
    def assert_explanation_allowed(state: NodeSessionState) -> None:
        """Hard guard called by MCP tools and REST endpoints before returning ConceptSpec text."""
        if not state.explanation_unlocked or state.attempt_count_current_stage < 1:
            raise PedagogicalGateError(
                "Explanation is locked. Learner must submit a prediction attempt first "
                "(Attempt-Before-Explain gate)."
            )

    @staticmethod
    def advance_to_verification(state: NodeSessionState) -> NodeSessionState:
        if state.fsm_stage != FSMStage.TEACH_ATOMIC:
            raise PedagogicalGateError(
                f"Cannot enter verification from stage '{state.fsm_stage.value}'."
            )
        state.fsm_stage = FSMStage.VERIFY_PROBE
        state.hint_level_current_probe = 0
        return state

    @staticmethod
    def request_hint(state: NodeSessionState) -> tuple[NodeSessionState, int, bool]:
        """Gate 2: Deterministic Hint Ladder (0 -> 3).

        Returns (updated_state, new_hint_level, marks_attempt_assisted).
        Level 1: Analogy / orientation hint.
        Level 2: Narrower sub-question targeting missing invariant.
        Level 3: Scaffolded partial outline (caps ladder; marks attempt as Assisted).
        """
        if state.fsm_stage not in (FSMStage.VERIFY_PROBE, FSMStage.REMEDIATE, FSMStage.MASTERED_REVIEW):
            raise PedagogicalGateError(
                f"Hints are only available during active verification, not '{state.fsm_stage.value}'."
            )
        if state.hint_level_current_probe >= MAX_HINT_LEVEL:
            raise PedagogicalGateError(
                "Maximum hint level (3) reached. Learner must attempt a response or explicitly "
                "reveal solution (which logs Assisted=True and blocks progression)."
            )

        state.hint_level_current_probe += 1
        marks_assisted = state.hint_level_current_probe >= MAX_HINT_LEVEL
        return state, state.hint_level_current_probe, marks_assisted

    @staticmethod
    def apply_rubric_grade(
        state: NodeSessionState,
        grade: RubricGraderOutput,
        primitive: VerificationPrimitive,
        *,
        answer_revealed: bool = False,
        now: datetime,
    ) -> tuple[NodeSessionState, str]:
        """Gate 3 & 4: Prerequisite Drop-Down + Two-Stage Provisional -> Mastered Lock.

        Returns (updated_state, transition_reason).
        """
        assisted = answer_revealed or (state.hint_level_current_probe >= MAX_HINT_LEVEL)

        # Record any newly detected misconceptions
        for m in grade.detected_misconceptions:
            if m not in state.active_misconceptions:
                state.active_misconceptions.append(m)

        # Prerequisite Drop-Down takes priority if grader isolates an upstream gap
        if not grade.passed and grade.upstream_prereq_gap_slug:
            state.fsm_stage = FSMStage.PREREQ_DROPDOWN
            return state, f"prereq_dropdown:{grade.upstream_prereq_gap_slug}"

        # Failed or assisted attempt cannot promote mastery
        if not grade.passed or assisted:
            state.fsm_stage = FSMStage.REMEDIATE
            reason = "assisted_attempt_blocks_promotion" if assisted else "failed_rubric_invariants"
            return state, reason

        if state.suspended_parent_node_id is not None:
            if primitive not in (
                VerificationPrimitive.FEYNMAN_PROBE, VerificationPrimitive.SPOT_THE_FLAW,
                VerificationPrimitive.TRANSFER_CHALLENGE,
            ):
                raise PedagogicalGateError("Complete a verification probe to repair the prerequisite.")
            if state.mastery_status in (MasteryStatus.AVAILABLE, MasteryStatus.IN_PROGRESS):
                state.mastery_status = MasteryStatus.PROVISIONAL
                state.provisional_passed_at = now
            state.fsm_stage = (
                FSMStage.PROVISIONAL_WAIT if state.mastery_status == MasteryStatus.PROVISIONAL
                else FSMStage.MASTERED_REVIEW
            )
            return state, "prerequisite_repaired"

        # Passed unassisted! Check whether this is Day-1 Provisional or Delayed Mastery Proof.
        if state.mastery_status in (MasteryStatus.AVAILABLE, MasteryStatus.IN_PROGRESS):
            state.mastery_status = MasteryStatus.PROVISIONAL
            state.provisional_passed_at = now
            state.fsm_stage = FSMStage.PROVISIONAL_WAIT
            state.hint_level_current_probe = 0
            return state, "promoted_to_provisional_awaiting_spacing_gap"

        if state.mastery_status in (MasteryStatus.PROVISIONAL, MasteryStatus.DECAYING):
            if primitive not in (
                VerificationPrimitive.TRANSFER_CHALLENGE,
                VerificationPrimitive.SPOT_THE_FLAW,
            ):
                raise PedagogicalGateError(
                    "Promotion to MASTERED requires an unassisted 'transfer_challenge' or 'spot_the_flaw' probe."
                )

            if state.provisional_passed_at is None:
                raise PedagogicalGateError("Missing provisional_passed_at timestamp.")

            elapsed = now - state.provisional_passed_at
            min_gap = timedelta(hours=MIN_MASTERY_SPACING_HOURS)
            if elapsed < min_gap:
                remaining_hrs = int((min_gap - elapsed).total_seconds() // 3600)
                return state, f"spacing_lock_active:{remaining_hrs}h_remaining"

            state.mastery_status = MasteryStatus.MASTERED
            state.mastered_at = now
            state.fsm_stage = FSMStage.MASTERED_REVIEW
            state.hint_level_current_probe = 0
            return state, "promoted_to_mastered_after_delayed_unassisted_transfer"

        # Maintenance review on an already Mastered node
        state.fsm_stage = FSMStage.MASTERED_REVIEW
        state.hint_level_current_probe = 0
        return state, "mastery_reinforced"


if __name__ == "__main__":
    # Self-test verifying all hard pedagogical gates run cleanly
    t0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    s = NodeSessionState(node_id="mvcc-snapshot-isolation")

    # 1. Explanation must fail before prediction attempt
    try:
        TutoringFSM.assert_explanation_allowed(s)
        raise AssertionError("Gate failed: explanation should be locked!")
    except PedagogicalGateError:
        pass

    # 2. Trivial prediction must fail
    try:
        TutoringFSM.submit_prediction_attempt(s, "idk tell me")
        raise AssertionError("Gate failed: trivial attempt should be rejected!")
    except PedagogicalGateError:
        pass

    # 3. Genuine prediction unlocks atomic explanation
    TutoringFSM.submit_prediction_attempt(
        s, "I think snapshot isolation lets two transactions read the same row version and write disjoint rows."
    )
    TutoringFSM.assert_explanation_allowed(s)
    TutoringFSM.advance_to_verification(s)

    # 4. Unassisted pass on Day 1 grants PROVISIONAL, never MASTERED
    good_grade = RubricGraderOutput(
        passed=True,
        fsrs_rating=3,
        covered_invariants=["Snapshot reads see committed state at tx start", "Write skew occurs on disjoint rows"],
        missing_invariants=[],
        detected_misconceptions=[],
        confidence=0.92,
        rationale="Correctly explained snapshot visibility and write skew invariant.",
    )
    s, reason = TutoringFSM.apply_rubric_grade(
        s, good_grade, VerificationPrimitive.FEYNMAN_PROBE, now=t0
    )
    assert s.mastery_status == MasteryStatus.PROVISIONAL, reason

    # 5. Trying to promote to MASTERED after only 24h stays locked
    s, reason = TutoringFSM.apply_rubric_grade(
        s, good_grade, VerificationPrimitive.TRANSFER_CHALLENGE, now=t0 + timedelta(hours=24)
    )
    assert s.mastery_status == MasteryStatus.PROVISIONAL and "spacing_lock_active" in reason

    # 6. Unassisted Transfer Challenge after 72h promotes to MASTERED
    s, reason = TutoringFSM.apply_rubric_grade(
        s, good_grade, VerificationPrimitive.TRANSFER_CHALLENGE, now=t0 + timedelta(hours=73)
    )
    assert s.mastery_status == MasteryStatus.MASTERED, reason
    print("All deterministic FSM pedagogical gate self-tests PASSED.")
