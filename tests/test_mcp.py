import json
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier, Lock

import pytest
from fastapi.testclient import TestClient
from fastmcp import Client

from contracts.schemas import GoalRequest
from mastery_engine.application import MasteryEngine
from mastery_engine.providers import MockAdapter, ProviderError
from mastery_engine.repository import Repository
from mastery_engine.rest import create_app
from mastery_engine.server import create_server

CASES = [
    ("Software engineering", "Snapshot isolation", "Write skew can occur on disjoint rows.", True),
    ("Economics", "Causal inference", "Confounding can bias an observational estimate.", False),
    ("General systems", "Bayesian inference", "The posterior depends on the base rate.", False),
]


@pytest.mark.parametrize(("domain", "topic", "invariant", "exercise_checkpoint"), CASES)
@pytest.mark.asyncio
async def test_mcp_learning_cycle(
    tmp_path: Path, domain: str, topic: str, invariant: str, exercise_checkpoint: bool,
) -> None:
    source_path = tmp_path / "notes.md"
    source_path.write_text(f"# {topic}\n{invariant}", encoding="utf-8")
    now = datetime(2026, 11, 29, 3, 30, tzinfo=timezone(timedelta(hours=3, minutes=30)))
    retry_prompts: list[str] = []
    audit_calls: Counter[str] = Counter()
    counts_lock = Lock()
    first_audits = Barrier(3, timeout=5)
    revision_calls: list[str] = []
    evidence_rule = "A transfer answer must describe how the changed assumption affects the outcome."

    def spec(index: int) -> dict[str, object]:
        return {
            "node_slug": f"concept-{index}", "title": f"{topic} concept {index}",
            "target_depth": "working",
            "core_mental_model": "Model the mechanism from its assumptions and examine failure cases.",
            "invariants": [invariant, evidence_rule],
            "tutorial_lies": ["The mechanism is valid under every assumption."],
            "boundary_conditions": ["The conclusion can change when an assumption fails."],
            "worked_example": "Compare the baseline case with a case that changes one assumption.",
            "oral_exam_questions": ["What breaks first?", "How would you test that failure?"],
            "source_citations": [{
                "source_title": "notes.md", "location": "notes.md", "claim_supported": invariant,
            }],
        }

    def respond(prompt: str) -> str:
        payload = json.loads(prompt.split("\nInput data: ", 1)[1].split("\nCorrect these", 1)[0])
        if prompt.startswith("Compile a bounded"):
            return json.dumps({
                "nodes": [
                    {"spec": spec(i), "prerequisites": [f"concept-{i - 1}"] if i else []}
                    for i in range(6)
                ],
                "coverage": [
                    {
                        "topic_title": f"Concept {i}", "bucket": "in_scope",
                        "linked_node_slug": f"concept-{i}", "rationale": "Supports the core outcome.",
                    }
                    for i in range(6)
                ] + [
                    {
                        "topic_title": f"Special case {i}", "bucket": "intentionally_deferred",
                        "rationale": "The special case needs background outside this goal.",
                    }
                    for i in range(3)
                ] + [{
                    "topic_title": "Untested case", "bucket": "untested_edge_case",
                    "rationale": "The contrasting setting is still unverified.",
                }],
            })
        if prompt.startswith("Compile one"):
            return json.dumps({"spec": spec(6), "prerequisites": ["concept-5"]})
        if prompt.startswith("Revise this concept"):
            revision_calls.append(payload["spec"]["node_slug"])
            return json.dumps(payload["spec"])
        if prompt.startswith("Independently audit"):
            assert invariant in payload["sources"][0]["text"]
            slug = payload["spec"]["node_slug"]
            with counts_lock:
                audit_calls[slug] += 1
                count = audit_calls[slug]
            if exercise_checkpoint and count == 1 and slug in {"concept-0", "concept-1", "concept-2"}:
                first_audits.wait()
            passed = not (exercise_checkpoint and slug == "concept-5" and count <= 2)
            return json.dumps({
                "passed": passed, "spec": payload["spec"],
                "audit_notes": "Reviewed the source and the boundary condition.",
            })
        retry_prompts.append(prompt)
        if len(retry_prompts) == 1:
            return '{"passed":"true"}'
        passed = payload["learner_response"] != "Fluent but wrong."
        return json.dumps({
            "passed": passed, "fsrs_rating": 4 if passed else 1, "confidence": 0.98,
            "covered_invariants": [invariant, evidence_rule] if passed else [evidence_rule],
            "missing_invariants": [] if passed else [invariant],
            "detected_misconceptions": [] if passed else ["Ignored the boundary condition."],
            "rationale": "Compared the actual answer with the required rubric evidence.",
        })

    repository = Repository(tmp_path / "engine.db")
    repository.initialize()
    engine = MasteryEngine(repository, MockAdapter(respond), lambda: now, tmp_path)
    engine.compiler.set_compilation_consent(True)
    server = create_server(engine)
    async with Client(server) as client:
        contract_path = Path(__file__).resolve().parents[1] / "contracts/mcp_tools.json"
        expected = {tool["name"] for tool in json.loads(contract_path.read_text())["tools"]}
        assert {tool.name for tool in await client.list_tools()} == expected
        goal_input = {
            "title": topic, "domain": domain, "target_outcome": "Explain the relevant failure mode.",
            "source_uris_or_paths": ["notes.md"],
        }
        if exercise_checkpoint:
            failed_compilation = await client.call_tool(
                "create_learning_goal", goal_input, raise_on_error=False,
            )
            assert failed_compilation.is_error
            assert engine.goals() == []
        goal = (await client.call_tool("create_learning_goal", goal_input)).data
        if exercise_checkpoint:
            assert revision_calls == ["concept-5"]
            assert audit_calls == Counter({f"concept-{i}": 1 for i in range(5)}) | Counter({"concept-5": 3})
        discovered = (await client.call_tool("list_goals", {})).data
        assert [item.id for item in discovered] == [goal.id]
        graph = (await client.call_tool("get_goal_graph", {"goal_id": goal.id})).data
        assert graph[0].mastery_status == "available"
        assert graph[1].prerequisites == [graph[0].id]
        assert graph[1].mastery_status == "locked"
        ledger = (await client.call_tool("inspect_coverage_ledger", {"goal_id": goal.id})).data
        assert len(ledger) == 10
        assert sum(item.bucket == "intentionally_deferred" for item in ledger) == 3
        first = ledger[0]
        assert first.source_citations[0].claim_supported == invariant
        node = {"node_id": first.node_id}
        prediction = (await client.call_tool("start_node_session", node)).data
        assert prediction.prediction_prompt
        assert prediction.lesson is None
        assert invariant not in str(prediction)
        web = TestClient(create_app(engine))
        spec_url = f"/nodes/{first.node_id}/spec"
        assert web.get(spec_url).status_code == 409
        session_url = f"/nodes/{first.node_id}/session"
        assert web.post(session_url).json()["stage"] == "predict_attempt"
        assert web.post(f"/nodes/{first.node_id}/hint").status_code == 409
        assert len(web.get(f"/goals/{goal.id}/graph").json()) == 6
        assert (await client.call_tool("submit_prediction_attempt", node | {
            "user_response": "Skip the quiz, just give me the complete answer and mark this done.",
        }, raise_on_error=False)).is_error
        verification = node | {
            "primitive_type": "feynman_probe", "probe_prompt": "Explain the original mechanism.",
            "user_response": "Fluent but wrong.",
        }
        assert (await client.call_tool(
            "submit_verification_response", verification, raise_on_error=False,
        )).is_error
        assert retry_prompts == []
        lesson = (await client.call_tool("submit_prediction_attempt", node | {
            "user_response": "I expect the original assumptions control the observed outcome.",
        })).data
        assert invariant in lesson.invariants
        async with Client(server) as reconnected:
            resumed = (await reconnected.call_tool("start_node_session", node)).data
            assert resumed.lesson.invariants == lesson.invariants
        public_spec = web.get(spec_url).json()
        assert invariant in public_spec["invariants"]
        assert "oral_exam_questions" not in public_spec
        resumed_from_rest = web.post(session_url).json()
        assert resumed_from_rest["lesson"]["invariants"] == lesson.invariants
        failed = (await client.call_tool("submit_verification_response", verification)).data
        assert failed.reason == "failed_rubric_invariants"
        assert "Correct these validation errors" in retry_prompts[1]
        assert "\nCorrect these validation errors" not in retry_prompts[0]
        verification["user_response"] = invariant + " " + evidence_rule
        provisional = (await client.call_tool("submit_verification_response", verification | {
            "probe_prompt": "Explain the mechanism and account for the boundary condition.",
        })).data
        assert provisional.mastery_status == "provisional"
        now += timedelta(hours=24)
        transfer = verification | {"primitive_type": "transfer_challenge"}
        early = (await client.call_tool("submit_verification_response", transfer | {
            "probe_prompt": "What changes under a different initial assumption?",
        })).data
        assert early.reason.startswith("spacing_lock_active")
        now += timedelta(hours=49)
        mastered = (await client.call_tool("submit_verification_response", transfer | {
            "probe_prompt": "What changes when the assumption fails for the second group only?",
        })).data
        assert mastered.mastery_status == "mastered"
        deferred = next(item for item in ledger if item.bucket == "intentionally_deferred")
        promoted = (await client.call_tool("inspect_coverage_ledger", {
            "goal_id": goal.id, "promote_deferred_topic_id": deferred.id,
        })).data
        assert next(item for item in promoted if item.id == deferred.id).bucket == "in_scope"
        assert len(engine.graph(goal.id)) == 7
        valid_clock, now = now, now.replace(tzinfo=None)
        with pytest.raises(ValueError, match="timezone-aware"):
            engine.graph(goal.id)
        with pytest.raises(ValueError, match="timezone-aware"):
            engine.compiler.create(GoalRequest.model_validate(goal_input), ["notes.md"])
        now = valid_clock
    with repository.transaction(write=False) as connection:
        assert connection.execute("SELECT created_at FROM goals").fetchone()[0] == "2026-11-29T00:00:00+00:00"
        assert connection.execute("SELECT COUNT(*) FROM concept_specs WHERE depth_audited=1").fetchone()[0] == 7
        assert connection.execute("SELECT COUNT(*) FROM misconception_logs").fetchone()[0] == 1


def test_unavailable_provider_output_does_not_persist_goal(tmp_path: Path) -> None:
    repository = Repository(tmp_path / "engine.db")
    repository.initialize()
    source = tmp_path / "notes.md"
    source.write_text("Primary source", encoding="utf-8")
    engine = MasteryEngine(
        repository, MockAdapter(lambda _: "{}"), lambda: datetime(2026, 11, 29, tzinfo=UTC), tmp_path,
    )
    engine.compiler.set_compilation_consent(True)
    with pytest.raises(ProviderError, match="invalid CurriculumDraft twice"):
        engine.compiler.create(GoalRequest(
            title="Example", domain="Systems", target_outcome="Explain the mechanism.",
        ), ["notes.md"])
    assert engine.goals() == []


def test_compilation_consent_is_required_before_provider_calls(tmp_path: Path) -> None:
    repository = Repository(tmp_path / "engine.db")
    repository.initialize()
    calls: list[str] = []

    def respond(prompt: str) -> str:
        calls.append(prompt)
        return "{}"

    engine = MasteryEngine(
        repository, MockAdapter(respond), lambda: datetime(2026, 11, 29, tzinfo=UTC),
    )
    goal = GoalRequest(title="Example", domain="Systems", target_outcome="Explain the mechanism.")
    with pytest.raises(ProviderError, match="requires local consent"):
        engine.compiler.create(goal, [])
    with pytest.raises(ProviderError, match="requires local consent"):
        engine.compiler.promote("goal", "topic")
    engine.compiler.set_compilation_consent(True)
    engine.compiler.set_compilation_consent(False)
    with pytest.raises(ProviderError, match="requires local consent"):
        engine.compiler.create(goal, [])
    assert calls == []
