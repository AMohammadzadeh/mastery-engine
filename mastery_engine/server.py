"""Local FastMCP entry point for the mastery tools."""

import argparse
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import uvicorn
from fastmcp import FastMCP
from pydantic import BaseModel, Field

from contracts.schemas import (
    AtomicLesson,
    CoverageItem,
    GoalNode,
    GoalRequest,
    GoalSummary,
    Hint,
    ReviewItem,
)
from mastery_engine.application import GradedAttempt, MasteryEngine, ProbeType
from mastery_engine.providers import (
    APIAdapter,
    ClaudeCLIDelegationAdapter,
    GeminiCLIDelegationAdapter,
    ProviderAdapter,
    ProviderError,
    request_json,
)
from mastery_engine.repository import Repository
from mastery_engine.rest import create_app
from mastery_engine.tutoring import SessionView


def create_server(engine: MasteryEngine) -> FastMCP:
    server = FastMCP("mastery-engine")

    @server.tool
    def list_goals() -> list[GoalSummary]:
        """Find learning goals and their IDs across chats."""
        return engine.goals()

    @server.tool
    def get_goal_graph(goal_id: str) -> list[GoalNode]:
        """List concepts, learner status, and prerequisite IDs in prerequisite order."""
        return engine.graph(goal_id)

    @server.tool
    def create_learning_goal(
        title: str, target_outcome: str, domain: str, source_uris_or_paths: list[str] | None = None,
    ) -> GoalSummary:
        """Compile and depth-audit a grounded prerequisite graph and coverage ledger."""
        return engine.compiler.create(
            GoalRequest(title=title, target_outcome=target_outcome, domain=domain),
            source_uris_or_paths or [],
        )

    @server.tool
    def inspect_coverage_ledger(
        goal_id: str, promote_deferred_topic_id: str | None = None,
    ) -> list[CoverageItem]:
        """Inspect coverage, or compile a deferred topic and bring it into scope."""
        if promote_deferred_topic_id is not None:
            return engine.compiler.promote(goal_id, promote_deferred_topic_id)
        return engine.compiler.inspect(goal_id)

    @server.tool
    def start_node_session(node_id: str) -> SessionView:
        """Start or resume a node and obtain the current unlocked stage."""
        return engine.tutor.start_node_session(node_id)

    @server.tool
    def submit_prediction_attempt(
        node_id: str, user_response: Annotated[str, Field(min_length=20, max_length=16000)],
    ) -> AtomicLesson:
        """Submit a learner prediction to unlock the atomic lesson."""
        return engine.tutor.submit_prediction_attempt(node_id, user_response)

    @server.tool
    def request_hint(node_id: str) -> Hint:
        """Request the next hint level. Level three makes the attempt assisted."""
        return engine.tutor.request_hint(node_id)

    @server.tool
    def submit_verification_response(
        node_id: str,
        primitive_type: ProbeType,
        probe_prompt: Annotated[str, Field(min_length=1, max_length=8000)],
        user_response: Annotated[str, Field(min_length=1, max_length=16000)],
        answer_revealed: bool = False,
    ) -> GradedAttempt:
        """Send a learner response to the isolated grader and update learner state."""
        return engine.submit_verification_response(
            node_id, primitive_type, probe_prompt, user_response, answer_revealed,
        )

    @server.tool
    def get_due_interleaved_reviews(
        goal_id: str | None = None, limit: Annotated[int, Field(ge=1, le=50)] = 5,
    ) -> list[ReviewItem]:
        """Return due reviews and nearby concepts with active misconceptions."""
        return engine.tutor.get_due_interleaved_reviews(goal_id, limit)

    return server


class ProviderCheck(BaseModel):
    status: Annotated[str, Field(pattern="^ok$")]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("mastery.db"))
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--provider", choices=("claude", "gemini", "api"), required=True)
    parser.add_argument("--transport", choices=("stdio", "http", "rest"), default="stdio")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--check-provider", action="store_true",
                        help="Make a small non-interactive provider request and exit.")
    consent = parser.add_mutually_exclusive_group()
    consent.add_argument("--allow-compilation", dest="compilation", action="store_true")
    consent.add_argument("--disallow-compilation", dest="compilation", action="store_false")
    parser.set_defaults(compilation=None)
    args = parser.parse_args()
    provider: ProviderAdapter
    if args.provider == "claude":
        provider = ClaudeCLIDelegationAdapter()
    elif args.provider == "gemini":
        provider = GeminiCLIDelegationAdapter()
    else:
        endpoint = os.getenv("MASTERY_API_ENDPOINT")
        model = os.getenv("MASTERY_API_MODEL")
        key = os.getenv("MASTERY_API_KEY")
        if not endpoint or not model or not key:
            parser.error("API mode requires MASTERY_API_ENDPOINT, MASTERY_API_MODEL and MASTERY_API_KEY.")
        provider = APIAdapter(endpoint, model, key)
    if args.check_provider:
        try:
            request_json(provider, ProviderCheck, 'Return {"status":"ok"}.', {})
        except ProviderError as exc:
            parser.exit(1, f"{exc}\n")
        print("Non-interactive provider check passed.")
        return
    repo = Repository(args.db)
    repo.initialize()
    engine = MasteryEngine(repo, provider, lambda: datetime.now(UTC), args.source_root)
    if args.compilation is not None:
        engine.compiler.set_compilation_consent(args.compilation)
    if args.transport == "rest":
        uvicorn.run(create_app(engine), host="127.0.0.1", port=args.port)
        return
    server = create_server(engine)
    if args.transport == "http":
        server.run(transport="http", host="127.0.0.1", port=args.port)
    else:
        server.run(transport="stdio")


if __name__ == "__main__":
    main()
