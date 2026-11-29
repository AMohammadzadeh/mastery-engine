"""Graph-native FSRS-6 scheduling."""

import hashlib
import sqlite3
from datetime import datetime, timedelta

from fsrs import Card, Rating, Scheduler, State

from contracts.fsm import MIN_MASTERY_SPACING_HOURS, NodeSessionState
from contracts.schemas import MasteryStatus, ReviewItem

SCHEDULER = Scheduler(enable_fuzzing=False)

# Initial BKT parameters. Retention studies can calibrate these independently of FSRS.
GUESS = 0.20
SLIP = 0.10
LEARN = 0.05


def mastery_posterior(prior: float, correct: bool) -> float:
    known = prior * (1 - SLIP if correct else SLIP)
    unknown = (1 - prior) * (GUESS if correct else 1 - GUESS)
    posterior = known / (known + unknown)
    return posterior + (1 - posterior) * LEARN


def is_decaying(card_json: str | None, now: datetime) -> bool:
    if card_json is None:
        return False
    card = Card.from_json(card_json)
    return SCHEDULER.get_card_retrievability(card, now) < SCHEDULER.desired_retention


def record_review(
    connection: sqlite3.Connection,
    user_id: str,
    state: NodeSessionState,
    rating: Rating,
    now: datetime,
    *,
    correct: bool | None,
) -> None:
    row = connection.execute(
        """SELECT fsrs_card_json, mastery_probability FROM learner_node_state WHERE user_id = ? AND node_id = ?""",
        (user_id, state.node_id),
    ).fetchone()
    if row["fsrs_card_json"]:
        card = Card.from_json(row["fsrs_card_json"])
    else:
        digest = hashlib.sha256(f"{user_id}\0{state.node_id}".encode()).digest()
        card = Card(card_id=int.from_bytes(digest[:8]), due=now)
    was_review = card.state == State.Review
    card, _ = SCHEDULER.review_card(card, rating, review_datetime=now)
    if state.mastery_status == MasteryStatus.PROVISIONAL and state.provisional_passed_at:
        earliest = state.provisional_passed_at + timedelta(hours=MIN_MASTERY_SPACING_HOURS)
        card.due = max(card.due, earliest)
    probability = row["mastery_probability"]
    if correct is not None:
        probability = mastery_posterior(probability, correct)
    connection.execute(
        """UPDATE learner_node_state SET fsrs_card_json = ?, fsrs_stability = ?,
           fsrs_difficulty = ?, fsrs_due_at = ?, fsrs_last_review_at = ?,
           mastery_probability = ?, review_count = review_count + 1,
           lapse_count = lapse_count + ? WHERE user_id = ? AND node_id = ?""",
        (
            card.to_json(), card.stability, card.difficulty, card.due.isoformat(),
            now.isoformat(), probability,
            was_review and rating == Rating.Again, user_id, state.node_id,
        ),
    )


def review_queue(
    connection: sqlite3.Connection, user_id: str, now: datetime, goal_id: str | None, limit: int
) -> list[ReviewItem]:
    rows = connection.execute(
        """SELECT n.id, n.title, n.goal_id, s.mastery_status, s.fsrs_card_json,
                  s.fsrs_due_at, s.provisional_passed_at
           FROM concept_nodes n
           JOIN concept_specs c ON c.node_id = n.id AND c.depth_audited = 1
           JOIN learner_node_state s ON s.node_id = n.id AND s.user_id = ?
           WHERE (? IS NULL OR n.goal_id = ?)
             AND s.mastery_status IN ('provisional', 'mastered', 'decaying', 'in_progress')
             AND s.fsm_stage != 'prereq_dropdown'
           ORDER BY s.fsrs_due_at, n.order_index, n.id""",
        (user_id, goal_id, goal_id),
    ).fetchall()
    due: list[sqlite3.Row] = []
    for row in rows:
        if row["mastery_status"] == MasteryStatus.PROVISIONAL and row["provisional_passed_at"]:
            provisional_at = datetime.fromisoformat(row["provisional_passed_at"])
            if now < provisional_at + timedelta(hours=MIN_MASTERY_SPACING_HOURS):
                continue
        scheduled = row["fsrs_due_at"] and datetime.fromisoformat(row["fsrs_due_at"]) <= now
        decaying = row["mastery_status"] == MasteryStatus.DECAYING
        if row["mastery_status"] == MasteryStatus.MASTERED:
            decaying = is_decaying(row["fsrs_card_json"], now)
        if scheduled or decaying:
            due.append(row)

    due_ids = {row["id"] for row in due}
    by_id = {row["id"]: row for row in rows}
    queue: list[ReviewItem] = []
    seen: set[str] = set()
    for row in due:
        queue.append(review_item(connection, user_id, row, adjacent=False))
        seen.add(row["id"])
        if len(queue) == limit:
            break
        neighbors = connection.execute(
            """SELECT CASE WHEN prerequisite_node_id = ? THEN dependent_node_id
                            ELSE prerequisite_node_id END AS neighbor
               FROM concept_edges WHERE goal_id = ?
                 AND (prerequisite_node_id = ? OR dependent_node_id = ?) ORDER BY neighbor""",
            (row["id"], row["goal_id"], row["id"], row["id"]),
        )
        for (neighbor,) in neighbors:
            if neighbor in seen or neighbor in due_ids or neighbor not in by_id:
                continue
            candidate = by_id[neighbor]
            if candidate["mastery_status"] != MasteryStatus.MASTERED:
                continue
            queue.append(review_item(connection, user_id, candidate, adjacent=True))
            seen.add(neighbor)
            break
        if len(queue) == limit:
            break
    return queue


def review_item(
    connection: sqlite3.Connection, user_id: str, row: sqlite3.Row, *, adjacent: bool
) -> ReviewItem:
    misconceptions = connection.execute(
        """SELECT DISTINCT misconception_summary FROM misconception_logs
           WHERE user_id = ? AND node_id = ? AND status = 'active'
           ORDER BY misconception_summary""",
        (user_id, row["id"]),
    )
    return ReviewItem(
        node_id=row["id"], title=row["title"], adjacent=adjacent,
        due_at=row["fsrs_due_at"], active_misconceptions=[value for (value,) in misconceptions],
    )
