"""Shared application entry points for the MCP transport."""

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Literal

from contracts.fsm import PedagogicalGateError, TutoringFSM
from contracts.schemas import (
    FSMStage,
    GoalNode,
    GoalSummary,
    GradedAttempt,
    MasteryStatus,
    StudySpec,
    VerificationPrimitive,
)
from mastery_engine.curriculum import GoalCompilerService
from mastery_engine.grading import RubricGraderService
from mastery_engine.providers import ProviderAdapter
from mastery_engine.repository import (
    Repository,
    load_session,
    require_node,
    session_revision,
    utc_datetime,
)
from mastery_engine.scheduling import is_decaying
from mastery_engine.tutoring import TutoringService

ProbeType = Literal["diagnostic_triage", "feynman_probe", "spot_the_flaw", "transfer_challenge"]


class MasteryEngine:
    def __init__(
        self,
        repository: Repository,
        provider: ProviderAdapter,
        clock: Callable[[], datetime],
        source_root: Path | None = None,
    ) -> None:
        self.repository = repository
        self.clock = clock
        self.tutor = TutoringService(repository, clock=clock)
        self.compiler = GoalCompilerService(repository, provider, clock, source_root)
        self.grader = RubricGraderService(provider)

    def submit_verification_response(
        self, node_id: str, primitive_type: ProbeType, probe_prompt: str,
        user_response: str, answer_revealed: bool = False,
    ) -> GradedAttempt:
        if not probe_prompt.strip() or not user_response.strip():
            raise PedagogicalGateError("Verification requires a prompt and a learner response.")
        with self.repository.transaction(write=False) as connection:
            node = require_node(connection, node_id)
            user_id = self.tutor.user_id
            state = load_session(connection, user_id, node_id)
            if state.fsm_stage not in (
                FSMStage.TEACH_ATOMIC, FSMStage.VERIFY_PROBE, FSMStage.PROVISIONAL_WAIT,
                FSMStage.REMEDIATE, FSMStage.MASTERED_REVIEW,
            ):
                raise PedagogicalGateError("Verification is unavailable in this stage.")
            if state.fsm_stage == FSMStage.TEACH_ATOMIC and (
                not state.explanation_unlocked or state.attempt_count_current_stage < 1
            ):
                raise PedagogicalGateError("Submit a prediction before verification.")
            revision = session_revision(connection, user_id, node_id)
            spec = connection.execute(
                """SELECT invariants_json, boundary_conditions_json, tutorial_lies_json
                   FROM concept_specs WHERE node_id=?""", (node_id,),
            ).fetchone()
            prerequisites = [
                slug for (slug,) in connection.execute(
                    """SELECT n.slug FROM concept_nodes n JOIN concept_edges e
                       ON n.id=e.prerequisite_node_id WHERE e.goal_id=? AND e.dependent_node_id=?
                       AND e.relationship='requires'""", (node["goal_id"], node_id),
                )
            ]
            misconceptions = [
                summary for (summary,) in connection.execute(
                    """SELECT DISTINCT misconception_summary FROM misconception_logs
                       WHERE user_id=? AND node_id=? AND status='active'""", (user_id, node_id),
                )
            ]
            past_prompts = [
                prompt for (prompt,) in connection.execute(
                    """SELECT probe_prompt FROM verification_attempts WHERE user_id=? AND node_id=?
                       AND primitive_type!='predict_before_explain'
                       ORDER BY rowid DESC LIMIT 20""", (user_id, node_id),
                )
            ]
        if any(normalize(prompt) == normalize(probe_prompt) for prompt in past_prompts):
            raise PedagogicalGateError("Verification requires a fresh probe.")
        grade = self.grader.grade({
            **dict(spec), "node_title": node["title"], "primitive": primitive_type,
            "probe_prompt": probe_prompt, "learner_response": user_response,
            "prerequisites": prerequisites, "active_misconceptions": misconceptions,
            "recent_verification_prompts": past_prompts,
        })
        return self.tutor.record_graded_attempt(
            node_id, VerificationPrimitive(primitive_type), probe_prompt, user_response, grade,
            answer_revealed=answer_revealed, expected_revision=revision,
            grader_model=type(self.grader.provider).__name__,
        )

    def unlocked_spec(self, node_id: str) -> StudySpec:
        with self.repository.transaction(write=False) as connection:
            node = require_node(connection, node_id)
            state = load_session(connection, self.tutor.user_id, node_id)
            TutoringFSM.assert_explanation_allowed(state)
            if state.fsm_stage != FSMStage.TEACH_ATOMIC:
                raise PedagogicalGateError("The full specification is locked in this stage.")
            spec = connection.execute(
                """SELECT core_mental_model, worked_example, invariants_json, tutorial_lies_json,
                          boundary_conditions_json, source_citations_json
                   FROM concept_specs WHERE node_id=?""",
                (node_id,),
            ).fetchone()
            return StudySpec(
                node_slug=node["slug"], title=node["title"], target_depth=node["target_depth"],
                core_mental_model=spec["core_mental_model"], worked_example=spec["worked_example"],
                invariants=json.loads(spec["invariants_json"]),
                tutorial_lies=json.loads(spec["tutorial_lies_json"]),
                boundary_conditions=json.loads(spec["boundary_conditions_json"]),
                source_citations=json.loads(spec["source_citations_json"]),
            )

    def goals(self) -> list[GoalSummary]:
        with self.repository.transaction(write=False) as connection:
            return [
                GoalSummary.model_validate(dict(row))
                for row in connection.execute(
                    "SELECT id,title,target_outcome,domain FROM goals ORDER BY created_at,id"
                )
            ]

    def graph(self, goal_id: str) -> list[GoalNode]:
        with self.repository.transaction(write=False) as connection:
            if connection.execute("SELECT 1 FROM goals WHERE id=?", (goal_id,)).fetchone() is None:
                raise ValueError("Unknown learning goal.")
            edges: dict[str, list[str]] = {}
            for prereq, dependent in connection.execute(
                """SELECT prerequisite_node_id,dependent_node_id FROM concept_edges
                   WHERE goal_id=? AND relationship='requires' ORDER BY prerequisite_node_id""",
                (goal_id,),
            ):
                edges.setdefault(dependent, []).append(prereq)
            rows = connection.execute(
                """SELECT n.id,n.slug,n.title,n.target_depth,
                          COALESCE(s.mastery_status, 'locked') AS mastery_status, s.fsrs_card_json
                   FROM concept_nodes n LEFT JOIN learner_node_state s
                     ON s.node_id=n.id AND s.user_id=? WHERE n.goal_id=? ORDER BY n.order_index,n.id""",
                (self.tutor.user_id, goal_id),
            )
            now = utc_datetime(self.clock())
            graph: list[GoalNode] = []
            statuses: dict[str, MasteryStatus] = {}
            for row in rows:
                prereqs = edges.get(row["id"], [])
                status = MasteryStatus(row["mastery_status"])
                if status == MasteryStatus.MASTERED and is_decaying(row["fsrs_card_json"], now):
                    status = MasteryStatus.DECAYING
                if status == MasteryStatus.LOCKED and all(
                    statuses.get(node) in (
                        MasteryStatus.PROVISIONAL, MasteryStatus.MASTERED, MasteryStatus.DECAYING,
                    )
                    for node in prereqs
                ):
                    status = MasteryStatus.AVAILABLE
                statuses[row["id"]] = status
                graph.append(GoalNode(
                    id=row["id"], slug=row["slug"], title=row["title"],
                    target_depth=row["target_depth"], mastery_status=status, prerequisites=prereqs,
                ))
            return graph


def normalize(value: str) -> str:
    return " ".join(value.casefold().split())
