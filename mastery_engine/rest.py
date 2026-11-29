"""Local REST endpoints for the companion dashboard."""

from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse

from contracts.fsm import PedagogicalGateError
from contracts.schemas import ConceptSpec, CoverageItem, GoalNode, GoalSummary, ReviewItem
from mastery_engine.application import MasteryEngine
from mastery_engine.providers import ProviderError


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
    def concept_spec(node_id: str) -> ConceptSpec:
        return engine.unlocked_spec(node_id)

    @app.get("/reviews")
    def reviews(
        goal_id: str | None = None, limit: Annotated[int, Query(ge=1, le=50)] = 5,
    ) -> list[ReviewItem]:
        return engine.tutor.get_due_interleaved_reviews(goal_id, limit)

    return app
