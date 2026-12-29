"""The HTTP service: plans, prices and health. It answers, it never controls."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

import highspy
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from wattplan import __version__
from wattplan.evaluate import compare_session, evaluate
from wattplan.models import (
    Broker,
    EvaluateBody,
    Evaluation,
    EvComparison,
    EvSession,
    PlanBody,
    PlanResult,
    SensorSettings,
    Settings,
    explain_errors,
    utc_now,
)
from wattplan.mqtt import MqttPublisher
from wattplan.solver import plan

log = logging.getLogger("uvicorn.error")  # the server's own log, so messages show up there


class LastPlan(BaseModel):
    calculated_at: datetime
    status: str
    message: str


class Health(BaseModel):
    version: str
    solver_version: str
    last_plan: LastPlan | None


def create_app(
    settings: Settings,
    sensors: SensorSettings | None = None,
    find_broker: Callable[[], Broker | None] | None = None,
) -> FastAPI:
    """Without `find_broker` there are no sensors."""
    publisher = None
    if find_broker is not None:
        publisher = MqttPublisher(
            find_broker, sensors or SensorSettings(), __version__, clock=lambda: utc_now()
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if publisher is not None:
            publisher.start()
        yield
        if publisher is not None:
            await asyncio.to_thread(publisher.stop)

    app = FastAPI(title="WattPlan", version=__version__, lifespan=lifespan)
    zone = ZoneInfo(settings.timezone)
    solver_version = highspy.Highs().version()
    # A single worker: solves run outside the event loop, one at a time, others wait in line.
    solver_thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="solver")
    last_plan: LastPlan | None = None

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, err: RequestValidationError) -> JSONResponse:
        # FastAPI's own handler echoes the input, which fails when that input is NaN.
        # It also puts "body" first in every location.
        message, errors = explain_errors((item["loc"][1:], item["msg"]) for item in err.errors())
        log.warning("Rejected %s. %s", request.url.path, message)
        return JSONResponse({"message": message, "errors": errors}, status_code=422)

    @app.post("/plan")
    async def make_plan(body: PlanBody) -> PlanResult:
        nonlocal last_plan
        loop = asyncio.get_running_loop()
        try:
            result = await loop.run_in_executor(solver_thread, plan, body, settings)
        except Exception:
            log.exception("The solver crashed")
            result = PlanResult(status="error", message="Internal error, see the WattPlan log")
        last_plan = LastPlan(
            calculated_at=utc_now().astimezone(zone), status=result.status, message=result.message
        )
        log.info("Plan: %s in %.0f ms. %s", result.status, result.solve_ms, result.message)
        if publisher is not None:
            publisher.plan_finished(result)
        return result

    @app.post("/evaluate")
    def price_schedule(body: EvaluateBody) -> Evaluation:
        return evaluate(body, body.battery_w, settings)

    @app.post("/ev/compare")
    def compare_ev(body: EvSession) -> EvComparison:
        return compare_session(body, settings)

    @app.get("/health")
    async def health() -> Health:
        return Health(version=app.version, solver_version=solver_version, last_plan=last_plan)

    return app
