"""Source-grounded compilation and independent depth auditing."""

import json
import sqlite3
from collections.abc import Callable
from datetime import datetime
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from uuid import uuid4

from contracts.schemas import (
    AuditedSpec,
    ConceptSpec,
    CoverageBucket,
    CoverageItem,
    CurriculumDraft,
    CurriculumNode,
    GoalRequest,
    GoalSummary,
    GroundingPlan,
)
from mastery_engine.providers import Provider, ProviderError, request_json
from mastery_engine.repository import Repository
from mastery_engine.sources import Source, ingest_sources

COMPILE = """Compile a bounded curriculum of 6–15 atomic concepts with prerequisite slugs.
Ground every cited claim in the supplied source text. Copy source titles and locations
exactly as supplied. Include an in_scope entry for each node, at least three
intentionally_deferred entries with explicit reasons, and at least one untested_edge_case.
Add recommended_raw_reading pointers to exact chapters or sections where useful."""
AUDIT = """Independently audit this concept against the supplied sources.
Find misleading oversimplifications and counterexamples, check boundary conditions,
and write at least two distinct oral-exam probes. Correct the supplied specification
while preserving identity and target depth. Copy citation source titles and locations
exactly. Set passed only if the resulting spec is grounded and defensible."""


class DepthAuditorService:
    def __init__(self, provider: Provider) -> None:
        self.provider = provider

    def audit(self, spec: ConceptSpec, sources: list[Source]) -> AuditedSpec:
        result = request_json(
            self.provider, AuditedSpec, AUDIT,
            {"spec": spec.model_dump(mode="json"), "sources": source_payload(sources)},
        )
        updated = result.spec
        if not result.passed or (updated.node_slug, updated.title, updated.target_depth) != (
            spec.node_slug, spec.title, spec.target_depth,
        ):
            raise ProviderError(f"Depth audit rejected {spec.node_slug}.")
        for values, minimum in (
            (updated.invariants, 2), (updated.tutorial_lies, 1),
            (updated.boundary_conditions, 1), (updated.oral_exam_questions, 2),
        ):
            if len({value.strip().casefold() for value in values if value.strip()}) < minimum:
                raise ProviderError(f"Depth audit returned incomplete evidence for {spec.node_slug}.")
        allowed = {(source.title, source.location) for source in sources}
        if any((c.source_title, c.location) not in allowed for c in updated.source_citations):
            raise ProviderError(f"Depth audit cited an unavailable source for {spec.node_slug}.")
        return result


class GoalCompilerService:
    def __init__(
        self,
        repository: Repository,
        provider: Provider,
        clock: Callable[[], datetime],
        source_root: Path | None = None,
        user_id: str = "local_user",
    ) -> None:
        self.repository = repository
        self.provider = provider
        self.auditor = DepthAuditorService(provider)
        self.clock = clock
        self.source_root = source_root
        self.user_id = user_id

    def create(self, goal: GoalRequest, locations: list[str]) -> GoalSummary:
        if not locations:
            plan = request_json(
                self.provider, GroundingPlan,
                "Identify 2–4 canonical primary sources with direct public HTTPS URLs. "
                "Choose independent authoritative publishers and avoid redirecting URLs.",
                goal.model_dump(),
            )
            locations = plan.urls
            if any(not location.startswith("https://") for location in locations):
                raise ProviderError("Canonical grounding requires public HTTPS sources.")
            if len(set(locations)) < 2:
                raise ProviderError("Canonical grounding requires two distinct sources.")
        sources = ingest_sources(locations, self.source_root)
        draft = request_json(
            self.provider, CurriculumDraft, COMPILE,
            {"goal": goal.model_dump(), "sources": source_payload(sources)},
        )
        nodes = {node.spec.node_slug: node for node in draft.nodes}
        graph = {slug: node.prerequisites for slug, node in nodes.items()}
        if len(nodes) != len(draft.nodes) or any(set(deps) - nodes.keys() for deps in graph.values()):
            raise ProviderError("The curriculum contains duplicate nodes or unknown prerequisites.")
        try:
            ordered = list(TopologicalSorter(graph).static_order())
        except CycleError as exc:
            raise ProviderError("The curriculum contains a prerequisite cycle.") from exc
        in_scope = [item for item in draft.coverage if item.bucket == CoverageBucket.IN_SCOPE]
        if {item.linked_node_slug for item in in_scope} != nodes.keys() or len(in_scope) != len(nodes):
            raise ProviderError("Coverage must link one in-scope entry to each concept.")
        deferred = [item for item in draft.coverage if item.bucket == CoverageBucket.INTENTIONALLY_DEFERRED]
        if (
            len({item.topic_title.strip().casefold() for item in deferred}) < 3
            or any(len(item.rationale.strip()) < 15 for item in deferred)
            or not any(item.bucket == CoverageBucket.UNTESTED_EDGE_CASE for item in draft.coverage)
            or any(item.linked_node_slug and item.linked_node_slug not in nodes
                   for item in draft.coverage)
        ):
            raise ProviderError("Coverage requires explicit deferrals and untested edge cases.")

        audits = {slug: self.auditor.audit(nodes[slug].spec, sources) for slug in ordered}
        goal_id = uuid4().hex
        identifiers = {slug: uuid4().hex for slug in ordered}
        now = self.clock().isoformat()
        with self.repository.transaction() as connection:
            connection.execute(
                """INSERT INTO goals (id,title,description,domain,target_outcome,status,
                    created_at,updated_at) VALUES (?,?,'',?,?,'active',?,?)""",
                (goal_id, goal.title, goal.domain, goal.target_outcome, now, now),
            )
            connection.executemany(
                """INSERT INTO grounding_sources
                    (id,goal_id,source_type,title,uri_or_path,content_hash,extracted_summary,created_at)
                    VALUES (?,?,?,?,?,?,?,?)""",
                [(uuid4().hex, goal_id, s.kind, s.title, s.location, s.digest, s.text, now)
                 for s in sources],
            )
            for index, slug in enumerate(ordered):
                self._insert_node(
                    connection, goal_id, identifiers[slug], index, audits[slug],
                    [identifiers[dep] for dep in graph[slug]], now,
                )
            for entry in draft.coverage:
                linked_slug = entry.linked_node_slug
                citations = (
                    audits[linked_slug].spec.model_dump(mode="json")["source_citations"]
                    if linked_slug else []
                )
                connection.execute(
                    """INSERT INTO coverage_ledger (id,goal_id,topic_title,bucket,linked_node_id,
                        rationale,recommended_raw_reading,source_citations_json,created_at,updated_at)
                        VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        uuid4().hex, goal_id, entry.topic_title, entry.bucket, identifiers.get(linked_slug or ""),
                        entry.rationale, entry.recommended_raw_reading, json.dumps(citations), now, now,
                    ),
                )
        return GoalSummary(id=goal_id, **goal.model_dump())

    def _insert_node(
        self, connection: sqlite3.Connection, goal_id: str, node_id: str, index: int,
        audit: AuditedSpec, prereqs: list[str], now: str,
    ) -> None:
        spec = audit.spec
        connection.execute(
            """INSERT INTO concept_nodes (id,goal_id,slug,title,target_depth,order_index,created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (node_id, goal_id, spec.node_slug, spec.title, spec.target_depth, index, now),
        )
        connection.execute(
            """INSERT INTO concept_specs (id,node_id,core_mental_model,invariants_json,
                tutorial_lies_json,boundary_conditions_json,worked_example,oral_exam_questions_json,
                source_citations_json,depth_audited,depth_audit_notes,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,1,?,?)""",
            (
                uuid4().hex, node_id, spec.core_mental_model, json.dumps(spec.invariants),
                json.dumps(spec.tutorial_lies), json.dumps(spec.boundary_conditions),
                spec.worked_example, json.dumps(spec.oral_exam_questions),
                json.dumps(spec.model_dump(mode="json")["source_citations"]), audit.audit_notes, now,
            ),
        )
        connection.execute(
            """INSERT INTO learner_node_state (user_id,node_id,mastery_status,fsm_stage,updated_at)
               VALUES (?,?,?, 'diagnose',?)""",
            (self.user_id, node_id, "locked" if prereqs else "available", now),
        )
        connection.executemany(
            "INSERT INTO concept_edges (goal_id,prerequisite_node_id,dependent_node_id) VALUES (?,?,?)",
            [(goal_id, prereq, node_id) for prereq in set(prereqs)],
        )

    def inspect(self, goal_id: str) -> list[CoverageItem]:
        with self.repository.transaction(write=False) as connection:
            if connection.execute("SELECT id FROM goals WHERE id=?", (goal_id,)).fetchone() is None:
                raise ValueError("Unknown learning goal.")
            rows = connection.execute(
                """SELECT l.*, n.slug FROM coverage_ledger l
                   LEFT JOIN concept_nodes n ON n.id = l.linked_node_id
                   WHERE l.goal_id = ? ORDER BY l.rowid""", (goal_id,),
            )
            return [
                CoverageItem(
                    id=row["id"], topic_title=row["topic_title"], bucket=row["bucket"],
                    node_id=row["linked_node_id"], linked_node_slug=row["slug"],
                    rationale=row["rationale"], recommended_raw_reading=row["recommended_raw_reading"],
                    source_citations=json.loads(row["source_citations_json"]),
                ) for row in rows
            ]

    def promote(self, goal_id: str, item_id: str) -> list[CoverageItem]:
        with self.repository.transaction(write=False) as connection:
            topic = connection.execute(
                """SELECT l.topic_title,l.rationale,g.target_outcome FROM coverage_ledger l
                   JOIN goals g ON g.id=l.goal_id WHERE l.goal_id=? AND l.id=?
                   AND l.bucket='intentionally_deferred'""", (goal_id, item_id),
            ).fetchone()
            existing = dict(connection.execute(
                "SELECT slug,id FROM concept_nodes WHERE goal_id=?", (goal_id,),
            ))
            sources = [
                Source(location=row["uri_or_path"], kind=row["source_type"], title=row["title"],
                       text=row["extracted_summary"])
                for row in connection.execute("SELECT * FROM grounding_sources WHERE goal_id=?", (goal_id,))
            ]
        if topic is None or not sources or len(existing) >= 15:
            raise ValueError("Promotion requires a deferred topic, grounding sources, and room in the graph.")
        node = request_json(
            self.provider, CurriculumNode,
            "Compile one concept for the deferred topic. Use a new slug, explicit existing "
            "prerequisites, and citations with the exact source titles and locations.",
            {"topic": dict(topic), "existing_slugs": list(existing), "sources": source_payload(sources)},
        )
        if node.spec.node_slug in existing or set(node.prerequisites) - existing.keys():
            raise ProviderError("Promotion returned an invalid node or prerequisites.")
        audit = self.auditor.audit(node.spec, sources)
        now, node_id = self.clock().isoformat(), uuid4().hex
        with self.repository.transaction() as connection:
            count, index = connection.execute(
                "SELECT COUNT(*), COALESCE(MAX(order_index), -1) + 1 FROM concept_nodes WHERE goal_id=?",
                (goal_id,),
            ).fetchone()
            if count >= 15:
                raise ValueError("The goal already has 15 nodes.")
            result = connection.execute(
                """UPDATE coverage_ledger SET bucket='in_scope', rationale=?, source_citations_json=?,
                    updated_at=? WHERE id=? AND goal_id=? AND bucket='intentionally_deferred'""",
                (
                    "The learner promoted this topic into scope. Original rationale: " + topic["rationale"],
                    json.dumps(audit.spec.model_dump(mode="json")["source_citations"]), now, item_id, goal_id,
                ),
            )
            if result.rowcount != 1:
                raise ValueError("The topic has already been promoted.")
            self._insert_node(connection, goal_id, node_id, index, audit,
                              [existing[slug] for slug in node.prerequisites], now)
            connection.execute("UPDATE coverage_ledger SET linked_node_id=? WHERE id=?", (node_id, item_id))
        return self.inspect(goal_id)


def source_payload(sources: list[Source]) -> list[dict[str, object]]:
    return [source.model_dump() for source in sources]
