"""Local REST endpoints for the companion dashboard."""

from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from contracts.fsm import PedagogicalGateError
from contracts.schemas import (
    AtomicLesson,
    CoverageItem,
    GoalNode,
    GoalRequest,
    GoalSummary,
    GradedAttempt,
    Hint,
    ReviewItem,
    SessionView,
    StudySpec,
)
from mastery_engine.application import MasteryEngine, ProbeType
from mastery_engine.providers import ProviderError


class CreateGoal(GoalRequest):
    source_uris_or_paths: list[str] = Field(default_factory=list, max_length=8)


class Prediction(BaseModel):
    user_response: str = Field(min_length=20, max_length=16000)


class Verification(BaseModel):
    primitive_type: ProbeType
    probe_prompt: str = Field(min_length=1, max_length=8000)
    user_response: str = Field(min_length=1, max_length=16000)
    answer_revealed: bool = False


def create_app(engine: MasteryEngine) -> FastAPI:
    app = FastAPI(title="Mastery Engine")

    @app.exception_handler(PedagogicalGateError)
    async def gated(_request: Request, exc: PedagogicalGateError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(ValueError)
    async def bad_request(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(ProviderError)
    async def provider_error(_request: Request, exc: ProviderError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=502)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/goals")
    def goals() -> list[GoalSummary]:
        return engine.goals()

    @app.post("/goals", status_code=201)
    def create_goal(request: CreateGoal) -> GoalSummary:
        goal = GoalRequest.model_validate(request.model_dump())
        return engine.compiler.create(goal, request.source_uris_or_paths)

    @app.get("/goals/{goal_id}/graph")
    def graph(goal_id: str) -> list[GoalNode]:
        return engine.graph(goal_id)

    @app.get("/goals/{goal_id}/coverage")
    def coverage(goal_id: str) -> list[CoverageItem]:
        return engine.compiler.inspect(goal_id)

    @app.post("/goals/{goal_id}/coverage/{item_id}/promote")
    def promote(goal_id: str, item_id: str) -> list[CoverageItem]:
        return engine.compiler.promote(goal_id, item_id)

    @app.get("/nodes/{node_id}/spec")
    def concept_spec(node_id: str) -> StudySpec:
        return engine.unlocked_spec(node_id)

    @app.post("/nodes/{node_id}/session")
    def start_session(node_id: str) -> SessionView:
        return engine.tutor.start_node_session(node_id)

    @app.post("/nodes/{node_id}/prediction")
    def submit_prediction(node_id: str, prediction: Prediction) -> AtomicLesson:
        return engine.tutor.submit_prediction_attempt(node_id, prediction.user_response)

    @app.post("/nodes/{node_id}/hint")
    def request_hint(node_id: str) -> Hint:
        return engine.tutor.request_hint(node_id)

    @app.post("/nodes/{node_id}/verification")
    def submit_verification(node_id: str, verification: Verification) -> GradedAttempt:
        return engine.submit_verification_response(
            node_id, verification.primitive_type, verification.probe_prompt,
            verification.user_response, verification.answer_revealed,
        )

    @app.get("/reviews")
    def reviews(
        goal_id: str | None = None, limit: Annotated[int, Query(ge=1, le=50)] = 5,
    ) -> list[ReviewItem]:
        return engine.tutor.get_due_interleaved_reviews(goal_id, limit)

    return app
