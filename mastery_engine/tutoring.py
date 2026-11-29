"""Transactional tutoring actions backed by the deterministic FSM."""

import json
import sqlite3
from collections.abc import Callable
from datetime import datetime
from uuid import uuid4

from fsrs import Rating

from contracts.fsm import MAX_HINT_LEVEL, NodeSessionState, PedagogicalGateError, TutoringFSM
from contracts.schemas import (
    AtomicLesson,
    FSMStage,
    GradedAttempt,
    Hint,
    MasteryStatus,
    ReviewItem,
    RubricGraderOutput,
    SessionView,
    VerificationPrimitive,
)
from mastery_engine.repository import (
    Repository,
    load_session,
    require_node,
    save_session,
    session_revision,
    utc_datetime,
)
from mastery_engine.scheduling import is_decaying, record_review, review_queue

HINTS = (
    "Think of an analogous situation and identify the pieces that play the same roles.",
    "Identify the condition your answer depends on. What changes when it fails?",
    "State the initial conditions, trace one step at a time, then check the resulting outcome.",
)


class TutoringService:
    def __init__(
        self, repository: Repository, *, clock: Callable[[], datetime], user_id: str = "local_user"
    ) -> None:
        self.repository = repository
        self.clock = clock
        self.user_id = user_id

    def _now(self) -> datetime:
        return utc_datetime(self.clock())

    def start_node_session(self, node_id: str) -> SessionView:
        with self.repository.transaction() as connection:
            now = self._now()
            node = require_node(connection, node_id)
            prior = connection.execute(
                """SELECT mastery_status, fsrs_card_json FROM learner_node_state
                   WHERE user_id = ? AND node_id = ?""",
                (self.user_id, node_id),
            ).fetchone()
            if prior is None or prior["mastery_status"] == MasteryStatus.LOCKED:
                blocked = connection.execute(
                    """SELECT 1 FROM concept_edges e
                       LEFT JOIN learner_node_state s
                         ON s.node_id = e.prerequisite_node_id AND s.user_id = ?
                       WHERE e.goal_id = ? AND e.dependent_node_id = ?
                         AND e.relationship = 'requires'
                         AND COALESCE(s.mastery_status, 'locked')
                             NOT IN ('provisional', 'mastered', 'decaying') LIMIT 1""",
                    (self.user_id, node["goal_id"], node_id),
                ).fetchone()
                if blocked:
                    raise PedagogicalGateError("Complete the required prerequisite nodes first.")
                connection.execute(
                    """INSERT INTO learner_node_state
                           (user_id, node_id, mastery_status, fsm_stage, updated_at)
                       VALUES (?, ?, 'available', 'predict_attempt', ?)
                       ON CONFLICT(user_id, node_id) DO UPDATE SET
                           mastery_status = excluded.mastery_status,
                           fsm_stage = excluded.fsm_stage, updated_at = excluded.updated_at""",
                    (self.user_id, node_id, now.isoformat()),
                )
            state = load_session(connection, self.user_id, node_id)
            if (
                prior is not None and state.mastery_status == MasteryStatus.MASTERED
                and is_decaying(prior["fsrs_card_json"], now)
            ):
                state.mastery_status = MasteryStatus.DECAYING
                save_session(connection, self.user_id, state, now)
            if state.fsm_stage == FSMStage.DIAGNOSE:
                state.fsm_stage = FSMStage.PREDICT_ATTEMPT
                save_session(connection, self.user_id, state, now)
            repair = connection.execute(
                """SELECT node_id FROM learner_node_state
                   WHERE user_id = ? AND suspended_parent_node_id = ?""",
                (self.user_id, node_id),
            ).fetchone()
            prompt = (
                f"Predict how {node['title']} works and explain your reasoning."
                if state.fsm_stage == FSMStage.PREDICT_ATTEMPT else None
            )
            return SessionView(
                node_id=node_id, stage=state.fsm_stage, mastery_status=state.mastery_status,
                prediction_prompt=prompt, repair_node_id=repair["node_id"] if repair else None,
                lesson=self._unlocked_lesson(connection, state) if (
                    state.fsm_stage == FSMStage.TEACH_ATOMIC and state.explanation_unlocked
                    and state.attempt_count_current_stage > 0
                ) else None,
            )

    def submit_prediction_attempt(self, node_id: str, user_response: str) -> AtomicLesson:
        with self.repository.transaction() as connection:
            now = self._now()
            require_node(connection, node_id)
            state = load_session(connection, self.user_id, node_id)
            TutoringFSM.submit_prediction_attempt(state, user_response)
            lesson = self._unlocked_lesson(connection, state)
            connection.execute(
                """INSERT INTO verification_attempts
                       (id, user_id, node_id, primitive_type, probe_prompt, user_response,
                        passed, grader_rationale, created_at)
                   VALUES (?, ?, ?, 'predict_before_explain', ?, ?, 0, ?, ?)""",
                (
                    uuid4().hex, self.user_id, node_id, "Predict the mechanism and explain why.",
                    user_response, "Prediction accepted without grading.", now.isoformat(),
                ),
            )
            save_session(connection, self.user_id, state, now)
            return lesson

    @staticmethod
    def _unlocked_lesson(connection: sqlite3.Connection, state: NodeSessionState) -> AtomicLesson:
        TutoringFSM.assert_explanation_allowed(state)
        row = connection.execute(
            """SELECT core_mental_model, invariants_json, worked_example,
                      boundary_conditions_json FROM concept_specs WHERE node_id = ?""",
            (state.node_id,),
        ).fetchone()
        return AtomicLesson(
            core_mental_model=row["core_mental_model"],
            invariants=json.loads(row["invariants_json"]),
            worked_example=row["worked_example"],
            boundary_condition=json.loads(row["boundary_conditions_json"])[0],
        )

    def request_hint(self, node_id: str) -> Hint:
        with self.repository.transaction() as connection:
            node = require_node(connection, node_id)
            state = load_session(connection, self.user_id, node_id)
            self._begin_verification(state)
            _, level, assisted = TutoringFSM.request_hint(state)
            save_session(connection, self.user_id, state, self._now())
            misconception = connection.execute(
                """SELECT misconception_summary FROM misconception_logs WHERE user_id=? AND node_id=?
                   AND status='active' ORDER BY detected_at DESC, rowid DESC LIMIT 1""",
                (self.user_id, node_id),
            ).fetchone()
            focus = f"For {node['title']}:"
            if misconception is not None:
                focus += f" Test this prior misconception: {misconception['misconception_summary']}"
            elif level >= 2:
                rubric = connection.execute(
                    """SELECT invariants_json, boundary_conditions_json FROM concept_specs
                       WHERE node_id=?""", (node_id,),
                ).fetchone()
                if assisted:
                    focus += f" Check this invariant: {json.loads(rubric['invariants_json'])[0]}"
                else:
                    focus += (
                        f" Consider this boundary: {json.loads(rubric['boundary_conditions_json'])[0]}"
                    )
            return Hint(level=level, guidance=f"{focus} {HINTS[level - 1]}", assisted=assisted)

    @staticmethod
    def _begin_verification(state: NodeSessionState) -> None:
        if state.fsm_stage == FSMStage.TEACH_ATOMIC:
            TutoringFSM.assert_explanation_allowed(state)
            TutoringFSM.advance_to_verification(state)
            state.attempt_count_current_stage = 0
            state.explanation_unlocked = False
        elif state.fsm_stage == FSMStage.PROVISIONAL_WAIT:
            state.fsm_stage = FSMStage.VERIFY_PROBE

    def record_graded_attempt(
        self,
        node_id: str,
        primitive: VerificationPrimitive,
        probe_prompt: str,
        user_response: str,
        grade: RubricGraderOutput,
        *,
        answer_revealed: bool = False,
        expected_revision: tuple[object, ...] | None = None,
        grader_model: str | None = None,
    ) -> GradedAttempt:
        """Accept output from the isolated grader at the internal service boundary."""
        if primitive == VerificationPrimitive.PREDICT_BEFORE_EXPLAIN:
            raise PedagogicalGateError("Use the prediction action for pre-explanation attempts.")
        if not probe_prompt.strip() or not user_response.strip():
            raise PedagogicalGateError("Verification requires a prompt and a learner response.")
        with self.repository.transaction() as connection:
            now = self._now()
            node = require_node(connection, node_id)
            state = load_session(connection, self.user_id, node_id)
            self._begin_verification(state)
            if state.fsm_stage not in (
                FSMStage.VERIFY_PROBE, FSMStage.REMEDIATE, FSMStage.MASTERED_REVIEW,
            ):
                raise PedagogicalGateError("Verification is unavailable in this stage.")
            if expected_revision is not None and expected_revision != session_revision(
                connection, self.user_id, node_id,
            ):
                raise PedagogicalGateError("The tutoring session changed while grading. Retry the attempt.")
            normalized_prompt = " ".join(probe_prompt.casefold().split())
            past_prompts = connection.execute(
                """SELECT probe_prompt FROM verification_attempts WHERE user_id = ?
                   AND node_id = ? AND primitive_type != 'predict_before_explain'""",
                (self.user_id, node_id),
            )
            if any(" ".join(prompt.casefold().split()) == normalized_prompt
                   for (prompt,) in past_prompts):
                raise PedagogicalGateError("Verification requires a fresh probe.")

            hint_level = state.hint_level_current_probe
            assisted = answer_revealed or hint_level >= MAX_HINT_LEVEL
            _, reason = TutoringFSM.apply_rubric_grade(
                state, grade, primitive, answer_revealed=answer_revealed, now=now,
            )
            rating = Rating(grade.fsrs_rating) if grade.passed and not assisted else Rating.Again
            attempt_id = uuid4().hex
            connection.execute(
                """INSERT INTO verification_attempts
                       (id, user_id, node_id, primitive_type, probe_prompt, user_response,
                        hint_level_used, answer_revealed, grader_model, passed, assisted, fsrs_rating,
                        covered_invariants_json, missing_invariants_json, grader_rationale, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    attempt_id, self.user_id, node_id, primitive, probe_prompt, user_response,
                    hint_level, answer_revealed, grader_model, grade.passed, assisted, rating,
                    json.dumps(grade.covered_invariants), json.dumps(grade.missing_invariants),
                    grade.rationale, now.isoformat(),
                ),
            )
            repair_id = None
            if state.fsm_stage == FSMStage.PREREQ_DROPDOWN:
                repair_id = self._start_repair(
                    connection, state, node["goal_id"], grade.upstream_prereq_gap_slug, now,
                )
            for misconception in dict.fromkeys(grade.detected_misconceptions):
                connection.execute(
                    """INSERT INTO misconception_logs
                           (id, user_id, node_id, attempt_id, misconception_summary,
                            upstream_prereq_node_id, detected_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        uuid4().hex, self.user_id, node_id, attempt_id, misconception,
                        repair_id, now.isoformat(),
                    ),
                )
            if grade.passed and not assisted:
                connection.executemany(
                    """UPDATE misconception_logs SET status='resolved', resolved_at=?
                       WHERE user_id=? AND node_id=? AND status='active'
                         AND misconception_summary=?""",
                    [(now.isoformat(), self.user_id, node_id, summary)
                     for summary in grade.resolved_misconceptions],
                )
            resumed = None
            if reason == "prerequisite_repaired" and state.suspended_parent_node_id:
                resumed = state.suspended_parent_node_id
                parent = load_session(connection, self.user_id, resumed)
                parent.fsm_stage = FSMStage.REMEDIATE
                save_session(connection, self.user_id, parent, now)
                state.suspended_parent_node_id = None
            state.hint_level_current_probe = 0
            save_session(connection, self.user_id, state, now)
            record_review(
                connection, self.user_id, state, rating, now,
                correct=None if assisted else grade.passed,
            )
            return GradedAttempt(
                attempt_id=attempt_id, mastery_status=state.mastery_status, reason=reason,
                assisted=assisted, resumed_node_id=resumed,
            )

    def _start_repair(
        self,
        connection: sqlite3.Connection,
        state: NodeSessionState,
        goal_id: str,
        slug: str | None,
        now: datetime,
    ) -> str:
        repair = connection.execute(
            """SELECT n.id, s.suspended_parent_node_id, s.fsm_stage
               FROM concept_edges e JOIN concept_nodes n ON n.id = e.prerequisite_node_id
               JOIN concept_specs c ON c.node_id = n.id AND c.depth_audited = 1
               LEFT JOIN learner_node_state s ON s.node_id = n.id AND s.user_id = ?
               WHERE e.dependent_node_id = ? AND e.goal_id = ? AND n.goal_id = ?
                 AND e.relationship = 'requires' AND n.slug = ?""",
            (self.user_id, state.node_id, goal_id, goal_id, slug),
        ).fetchone()
        if repair is None:
            raise PedagogicalGateError("The grader identified an unavailable prerequisite.")
        if repair["suspended_parent_node_id"] or repair["fsm_stage"] == FSMStage.PREREQ_DROPDOWN:
            raise PedagogicalGateError("The prerequisite is already part of an active repair.")
        connection.execute(
            """INSERT INTO learner_node_state
                   (user_id, node_id, mastery_status, fsm_stage, suspended_parent_node_id, updated_at)
               VALUES (?, ?, 'available', 'predict_attempt', ?, ?)
               ON CONFLICT(user_id, node_id) DO UPDATE SET
                   mastery_status = CASE WHEN mastery_status = 'locked' THEN 'available'
                                         ELSE mastery_status END,
                   fsm_stage = 'predict_attempt', suspended_parent_node_id = excluded.suspended_parent_node_id,
                   attempt_count_current_stage = 0, hint_level_current_probe = 0,
                   explanation_unlocked = 0, updated_at = excluded.updated_at""",
            (self.user_id, repair["id"], state.node_id, now.isoformat()),
        )
        return str(repair["id"])

    def get_due_interleaved_reviews(
        self, goal_id: str | None = None, limit: int = 5
    ) -> list[ReviewItem]:
        if limit < 1:
            raise ValueError("Review limit must be positive.")
        with self.repository.transaction(write=False) as connection:
            return review_queue(connection, self.user_id, self._now(), goal_id, limit)
