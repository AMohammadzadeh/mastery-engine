"""SQLite storage for the local tutoring engine."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from contracts.fsm import NodeSessionState, PedagogicalGateError
from contracts.schemas import FSMStage, MasteryStatus

SCHEMA = Path(__file__).resolve().parents[1] / "db" / "schema.sql"


class Repository:
    def __init__(self, path: Path) -> None:
        self.path = path

    def initialize(self) -> None:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.executescript(SCHEMA.read_text(encoding="utf-8"))

    @contextmanager
    def transaction(self, *, write: bool = True) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection


def require_node(connection: sqlite3.Connection, node_id: str) -> sqlite3.Row:
    node = connection.execute(
        """SELECT n.*, s.depth_audited FROM concept_nodes n
           LEFT JOIN concept_specs s ON s.node_id = n.id WHERE n.id = ?""",
        (node_id,),
    ).fetchone()
    if node is None or not node["depth_audited"]:
        raise PedagogicalGateError("Node requires a depth-audited concept spec.")
    return node


def load_session(
    connection: sqlite3.Connection, user_id: str, node_id: str
) -> NodeSessionState:
    row = connection.execute(
        "SELECT * FROM learner_node_state WHERE user_id = ? AND node_id = ?",
        (user_id, node_id),
    ).fetchone()
    if row is None or row["mastery_status"] == MasteryStatus.LOCKED:
        raise PedagogicalGateError("Start an available node before submitting an attempt.")
    return NodeSessionState(
        node_id=node_id,
        mastery_status=MasteryStatus(row["mastery_status"]),
        fsm_stage=FSMStage(row["fsm_stage"]),
        attempt_count_current_stage=row["attempt_count_current_stage"],
        hint_level_current_probe=row["hint_level_current_probe"],
        explanation_unlocked=bool(row["explanation_unlocked"]),
        provisional_passed_at=datetime.fromisoformat(row["provisional_passed_at"])
        if row["provisional_passed_at"] else None,
        mastered_at=datetime.fromisoformat(row["mastered_at"]) if row["mastered_at"] else None,
        suspended_parent_node_id=row["suspended_parent_node_id"],
    )


def save_session(
    connection: sqlite3.Connection, user_id: str, state: NodeSessionState, now: datetime
) -> None:
    connection.execute(
        """UPDATE learner_node_state
           SET mastery_status = ?, fsm_stage = ?, attempt_count_current_stage = ?,
               hint_level_current_probe = ?, explanation_unlocked = ?, provisional_passed_at = ?,
               mastered_at = ?, suspended_parent_node_id = ?, updated_at = ?
           WHERE user_id = ? AND node_id = ?""",
        (
            state.mastery_status, state.fsm_stage, state.attempt_count_current_stage,
            state.hint_level_current_probe, state.explanation_unlocked,
            state.provisional_passed_at.isoformat() if state.provisional_passed_at else None,
            state.mastered_at.isoformat() if state.mastered_at else None,
            state.suspended_parent_node_id, now.isoformat(), user_id, state.node_id,
        ),
    )


def session_revision(connection: sqlite3.Connection, user_id: str, node_id: str) -> tuple[object, ...]:
    row = connection.execute(
        """SELECT updated_at, fsm_stage, mastery_status, review_count, hint_level_current_probe,
                  attempt_count_current_stage, suspended_parent_node_id
           FROM learner_node_state WHERE user_id=? AND node_id=?""",
        (user_id, node_id),
    ).fetchone()
    return tuple(row) if row is not None else ()


def utc_datetime(now: datetime) -> datetime:
    if now.utcoffset() is None:
        raise ValueError("The clock must return a timezone-aware datetime.")
    return now.astimezone(UTC)
