"""The analytics HTTP API (epic 3 #8 and #11; PRD 6.6).

Routes are thin (plan PD1): parse, call EvalService, map its errors. Every route is a plain `def`,
so FastAPI runs it in its thread pool: the store and the recipe probe block (PD2).

The lifespan (spec A13, plan PD3) re-scores before the executor starts and before uvicorn binds
its socket, so no read can see a run without current-version scores (Decision 20).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from analytics.api.errors import ApiError, Conflict, NotFound, StoredDataUnreadable
from analytics.api.sanitise import sanitise_all
from analytics.api.service import EvalService, ExecutorLike, Prober
from analytics.api.views import metrics_view, run_list_view, run_view
from analytics.config import Config
from analytics.executor import EvalPaths
from analytics.store import Store

logger = logging.getLogger(__name__)

_STATUS = {NotFound: 404, Conflict: 409, StoredDataUnreadable: 500}


@dataclass(frozen=True)
class ApiDeps:
    store: Store
    config: Config
    paths: EvalPaths
    executor: ExecutorLike
    analytics_sha: str
    open_probers: Callable[[Config], Mapping[str, Prober]]
    rescore: Callable[[], None]


class TriggerRequest(BaseModel):
    recipe: str = Field(min_length=1)


def create_app(deps: ApiDeps) -> FastAPI:
    service = EvalService(
        deps.store, deps.config, deps.paths, deps.executor, deps.analytics_sha
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        deps.rescore()
        deps.executor.start()
        try:
            app.state.probers = deps.open_probers(deps.config)
        except BaseException:
            deps.executor.stop(deps.config.api.shutdown_timeout_s)
            raise
        try:
            yield
        finally:
            if not deps.executor.stop(deps.config.api.shutdown_timeout_s):
                logger.warning(
                    "executor still busy after %d s; the active run resumes on the next start",
                    deps.config.api.shutdown_timeout_s,
                )
            for name, prober in app.state.probers.items():
                try:
                    prober.close()
                except Exception:
                    logger.exception(
                        "closing the probe client for recipe %s failed", name
                    )

    app = FastAPI(title="RAG eval analytics", version="1", lifespan=lifespan)

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> JSONResponse:
        status = _STATUS[type(error)]
        if status >= 500:
            logger.error("%s %s: %s", request.method, request.url.path, error.message)
        # Spec A8: a detail is not tied to one recipe, so every configured recipe's address goes.
        # The log above keeps the full text for debugging.
        detail = sanitise_all(error.message, deps.config.recipes)
        return JSONResponse(status_code=status, content={"detail": detail})

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/runs", status_code=202)
    def trigger(request: TriggerRequest) -> dict[str, Any]:
        result = service.trigger(request.recipe)
        return {
            **run_view(result.run, result.queue_position),
            "created": result.created,
        }

    @app.post("/runs/{run_id}/cancel")
    def cancel(run_id: int) -> dict[str, Any]:
        service.cancel(run_id)
        return {"id": run_id, "cancelled": True}

    @app.get("/recipes")
    def recipes(request: Request) -> dict[str, Any]:
        view = service.recipes(request.app.state.probers)
        return {"current_golden_version": view.current_golden_version, "recipes": view.entries}

    @app.get("/runs")
    def list_runs(recipe: str | None = None) -> dict[str, Any]:
        return {
            "runs": [
                run_list_view(item.run, item.queue_position, item.headline)
                for item in service.list_runs(recipe)
            ]
        }

    @app.get("/runs/{run_id}")
    def get_run(run_id: int) -> dict[str, Any]:
        detail = service.run_detail(run_id)
        return {
            **run_view(detail.run, detail.queue_position),
            "scorer_version": detail.scorer_version,
            "metrics_status": detail.metrics_status,
            "metrics": None if detail.metrics is None else metrics_view(detail.metrics),
        }

    @app.get("/runs/{run_id}/questions")
    def questions(run_id: int) -> dict[str, Any]:
        view = service.questions(run_id)
        return {
            "run_id": view.run_id,
            "scorer_version": view.scorer_version,
            "metrics_status": view.metrics_status,
            "golden_available": view.golden_available,
            "questions": view.questions,
        }

    @app.get("/compare")
    def compare(a: int, b: int) -> dict[str, Any]:
        return service.compare(a, b)

    return app
