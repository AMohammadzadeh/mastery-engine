from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fsrs import Card, State

from contracts.fsm import PedagogicalGateError
from contracts.schemas import FSMStage, MasteryStatus, RubricGraderOutput, VerificationPrimitive
from mastery_engine.repository import Repository
from mastery_engine.tutoring import TutoringService

START = datetime(2026, 11, 28, 12, tzinfo=UTC)
PREDICTION = "I expect the result to change when the starting conditions change."
PASS = RubricGraderOutput(
    passed=True, fsrs_rating=4, confidence=0.98,
    rationale="The response correctly explains the relevant invariant.",
)


@pytest.fixture
def repository(tmp_path: Path) -> Repository:
    repo = Repository(tmp_path / "test.db")
    repo.initialize()
    with repo.transaction() as connection:
        connection.execute(
            """INSERT INTO goals (id, title, description, domain, target_outcome,
                                  created_at, updated_at)
               VALUES ('goal', 'Learning goal', '', 'systems', 'Explain behavior', ?, ?)""",
            (START.isoformat(), START.isoformat()),
        )
        for node_id in ("base", "advanced"):
            connection.execute(
                """INSERT INTO concept_nodes (id, goal_id, slug, title, target_depth, created_at)
                   VALUES (?, 'goal', ?, ?, 'working', ?)""",
                (node_id, node_id, node_id, START.isoformat()),
            )
            connection.execute(
                """INSERT INTO concept_specs (id, node_id, core_mental_model, invariants_json,
                       tutorial_lies_json, boundary_conditions_json, worked_example,
                       oral_exam_questions_json, source_citations_json, depth_audited, updated_at)
                   VALUES (?, ?, 'Teaching content', '["First invariant", "Second invariant"]',
                           '["Oversimplification"]', '["Boundary"]', 'Example',
                           '["Question one", "Question two"]', '[]', 1, ?)""",
                (node_id, node_id, START.isoformat()),
            )
        connection.execute(
            """INSERT INTO concept_edges (goal_id, prerequisite_node_id, dependent_node_id)
               VALUES ('goal', 'base', 'advanced')"""
        )
    return repo


def test_prediction_and_hint_gates_persist(repository: Repository) -> None:
    tutor = TutoringService(repository, clock=lambda: START)
    with pytest.raises(PedagogicalGateError, match="prerequisite"):
        tutor.start_node_session("advanced")
    assert "Teaching content" not in tutor.start_node_session("base").model_dump_json()
    with pytest.raises(PedagogicalGateError, match="too short"):
        tutor.submit_prediction_attempt("base", "idk")
    with pytest.raises(PedagogicalGateError, match="unavailable"):
        tutor.record_graded_attempt(
            "base", VerificationPrimitive.FEYNMAN_PROBE, "Prompt", "Response", PASS,
        )
    assert tutor.submit_prediction_attempt("base", PREDICTION).core_mental_model == "Teaching content"
    for level in range(1, 4):
        tutor = TutoringService(repository, clock=lambda: START)
        hint = tutor.request_hint("base")
        assert hint.level == level
        assert "For base:" in hint.guidance
        if level == 2:
            assert "Consider this boundary: Boundary" in hint.guidance
    with pytest.raises(PedagogicalGateError, match="Maximum hint level"):
        tutor.request_hint("base")
    attempt = tutor.record_graded_attempt(
        "base", VerificationPrimitive.FEYNMAN_PROBE, "Prompt", "Response", PASS,
    )
    assert attempt.assisted
    assert attempt.mastery_status == MasteryStatus.IN_PROGRESS
    with repository.transaction(write=False) as connection:
        assert tuple(connection.execute(
            """SELECT assisted, hint_level_used, fsrs_rating FROM verification_attempts
               WHERE id = ?""",
            (attempt.attempt_id,),
        ).fetchone()) == (1, 3, 1)


def test_delayed_mastery_and_fsrs(repository: Repository) -> None:
    now = START
    tutor = TutoringService(repository, clock=lambda: now)
    tutor.start_node_session("base")
    tutor.submit_prediction_attempt("base", PREDICTION)
    initial = tutor.record_graded_attempt(
        "base", VerificationPrimitive.FEYNMAN_PROBE, "First", "Response", PASS,
    )
    assert initial.mastery_status == MasteryStatus.PROVISIONAL
    now += timedelta(hours=24)
    assert tutor.get_due_interleaved_reviews() == []
    early = tutor.record_graded_attempt(
        "base", VerificationPrimitive.TRANSFER_CHALLENGE, "Early", "Response", PASS,
    )
    assert early.reason.startswith("spacing_lock_active")
    now = START + timedelta(hours=73)
    with pytest.raises(PedagogicalGateError, match="fresh probe"):
        tutor.record_graded_attempt(
            "base", VerificationPrimitive.TRANSFER_CHALLENGE, " EARLY ", "Response", PASS,
        )
    result = tutor.record_graded_attempt(
        "base", VerificationPrimitive.TRANSFER_CHALLENGE, "Delayed", "Response", PASS,
    )
    assert result.mastery_status == MasteryStatus.MASTERED
    with repository.transaction(write=False) as connection:
        row = connection.execute("SELECT * FROM learner_node_state").fetchone()
        card = Card.from_json(row["fsrs_card_json"])
        assert card.stability == row["fsrs_stability"]
        assert card.difficulty == row["fsrs_difficulty"]
        assert card.due.isoformat() == row["fsrs_due_at"]
        assert card.last_review == now
        assert row["review_count"] == 3


def test_prerequisite_repair_resumes_parent(repository: Repository) -> None:
    now = START
    tutor = TutoringService(repository, clock=lambda: now)
    tutor.start_node_session("base")
    tutor.submit_prediction_attempt("base", PREDICTION)
    tutor.record_graded_attempt("base", VerificationPrimitive.FEYNMAN_PROBE, "First", "Answer", PASS)

    tutor.start_node_session("advanced")
    tutor.submit_prediction_attempt("advanced", PREDICTION)
    fail = RubricGraderOutput(
        passed=False, fsrs_rating=1, confidence=0.95,
        rationale="The prerequisite invariant was contradicted.",
        upstream_prereq_gap_slug="base", detected_misconceptions=["Incorrect initial condition"],
    )
    tutor.record_graded_attempt(
        "advanced", VerificationPrimitive.FEYNMAN_PROBE, "Probe", "Answer", fail,
    )
    assert tutor.start_node_session("advanced").repair_node_id == "base"
    assert tutor.start_node_session("advanced").stage == FSMStage.PREREQ_DROPDOWN
    tutor.submit_prediction_attempt("base", PREDICTION)
    repaired = tutor.record_graded_attempt(
        "base", VerificationPrimitive.FEYNMAN_PROBE, "Repair probe", "Answer", PASS,
    )
    assert repaired.reason == "prerequisite_repaired"
    assert repaired.mastery_status == MasteryStatus.PROVISIONAL
    assert repaired.resumed_node_id == "advanced"
    assert tutor.start_node_session("advanced").stage == FSMStage.REMEDIATE
    with repository.transaction(write=False) as connection:
        timestamp = connection.execute(
            "SELECT provisional_passed_at FROM learner_node_state WHERE node_id='base'",
        ).fetchone()[0]
        assert timestamp == START.isoformat()
    now += timedelta(hours=73)
    tutor.record_graded_attempt(
        "base", VerificationPrimitive.TRANSFER_CHALLENGE, "New context", "Answer", PASS,
    )
    queue = tutor.get_due_interleaved_reviews(goal_id="goal")
    assert [(item.node_id, item.adjacent) for item in queue] == [
        ("advanced", False), ("base", True),
    ]
    assert queue[0].active_misconceptions == ["Incorrect initial condition"]


def test_revealed_answer_cannot_be_replayed_as_unassisted(repository: Repository) -> None:
    tutor = TutoringService(repository, clock=lambda: START)
    tutor.start_node_session("base")
    tutor.submit_prediction_attempt("base", PREDICTION)
    revealed = tutor.record_graded_attempt(
        "base", VerificationPrimitive.FEYNMAN_PROBE, "Probe", "Answer", PASS,
        answer_revealed=True,
    )
    assert revealed.assisted
    assert revealed.mastery_status == MasteryStatus.IN_PROGRESS
    with pytest.raises(PedagogicalGateError, match="fresh probe"):
        tutor.record_graded_attempt(
            "base", VerificationPrimitive.FEYNMAN_PROBE, "Probe", "Answer", PASS,
        )
    accepted = tutor.record_graded_attempt(
        "base", VerificationPrimitive.FEYNMAN_PROBE, "New probe", "Answer", PASS,
    )
    assert accepted.mastery_status == MasteryStatus.PROVISIONAL


def test_invalid_prerequisite_rolls_back_grade_and_review(repository: Repository) -> None:
    tutor = TutoringService(repository, clock=lambda: START)
    tutor.start_node_session("base")
    tutor.submit_prediction_attempt("base", PREDICTION)
    bad_gap = RubricGraderOutput(
        passed=False, fsrs_rating=1, confidence=0.95,
        rationale="The answer contradicts a supposed prerequisite.",
        upstream_prereq_gap_slug="advanced",
    )
    with pytest.raises(PedagogicalGateError, match="unavailable prerequisite"):
        tutor.record_graded_attempt(
            "base", VerificationPrimitive.FEYNMAN_PROBE, "Probe", "Answer", bad_gap,
        )
    assert tutor.start_node_session("base").stage == FSMStage.TEACH_ATOMIC
    with repository.transaction(write=False) as connection:
        assert connection.execute("SELECT COUNT(*) FROM verification_attempts").fetchone()[0] == 1
        assert connection.execute("SELECT review_count FROM learner_node_state").fetchone()[0] == 0


def test_lapses_require_graduated_fsrs_card(repository: Repository) -> None:
    tutor = TutoringService(repository, clock=lambda: START)
    tutor.start_node_session("base")
    tutor.submit_prediction_attempt("base", PREDICTION)
    for prompt in ("Initial review", "Learning retry"):
        tutor.record_graded_attempt(
            "base", VerificationPrimitive.FEYNMAN_PROBE, prompt, "Answer", PASS,
            answer_revealed=True,
        )
    with repository.transaction(write=False) as connection:
        row = connection.execute("SELECT * FROM learner_node_state").fetchone()
        assert Card.from_json(row["fsrs_card_json"]).state == State.Learning
        assert row["lapse_count"] == 0
    tutor.record_graded_attempt(
        "base", VerificationPrimitive.FEYNMAN_PROBE, "Graduating review", "Answer", PASS,
    )
    with repository.transaction(write=False) as connection:
        row = connection.execute("SELECT * FROM learner_node_state").fetchone()
        assert Card.from_json(row["fsrs_card_json"]).state == State.Review
    tutor.record_graded_attempt(
        "base", VerificationPrimitive.TRANSFER_CHALLENGE, "Failed review", "Answer", PASS,
        answer_revealed=True,
    )
    with repository.transaction(write=False) as connection:
        assert connection.execute("SELECT lapse_count FROM learner_node_state").fetchone()[0] == 1
