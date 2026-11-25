"""FastAPI 应用装配。"""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from flow_agent import __version__
from flow_agent.api.agent_card import router as agent_card_router
from flow_agent.api.canonical import router as canonical_router
from flow_agent.api.health import router as health_router
from flow_agent.api.oa import router as oa_router
from flow_agent.api.preview import router as preview_router
from flow_agent.api.workbench import router as workbench_router
from flow_agent.common.errors import OaError
from flow_agent.config import get_settings
from flow_agent.services.identity import IdentityService
from flow_agent.services.metrics import metrics
from flow_agent.services.ratelimit import SlidingWindowLimiter

settings = get_settings()
logger = logging.getLogger(__name__)


def _start_outbox_worker(stop: threading.Event) -> None:
    """后台消费 Outbox：通知失败会重试，成功后再标记 PROCESSED。"""

    from flow_agent.services.outbox import OutboxWorker

    def loop() -> None:
        worker = OutboxWorker()
        while not stop.wait(settings.outbox_interval_seconds):
            try:
                result = worker.process_once()
                if any(result.values()):
                    logger.info("outbox processed=%s", result)
            except Exception:  # noqa: BLE001 - 后台线程不能因单次失败退出
                logger.exception("outbox worker failed")

    threading.Thread(target=loop, name="outbox-worker", daemon=True).start()


@asynccontextmanager
async def lifespan(_: FastAPI):
    # 幂等补种演示身份矩阵；表未迁移时静默跳过，不阻塞服务启动。
    IdentityService().seed_defaults()
    stop = threading.Event()
    if settings.app_env != "test" and settings.outbox_worker_enabled:
        _start_outbox_worker(stop)
    try:
        yield
    finally:
        stop.set()


app = FastAPI(
    title=settings.app_name,
    version=__version__,
    description="物业行业协同办公入口 Agent（S3）",
    lifespan=lifespan,
)

app.include_router(health_router)
app.include_router(oa_router)
app.include_router(agent_card_router)
app.include_router(canonical_router)
app.include_router(preview_router)
app.include_router(workbench_router)

limiter = SlidingWindowLimiter(limit=settings.rate_limit_per_minute)


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    path = request.url.path
    if settings.app_env != "test" and path.startswith(("/agent/v1/", "/api/v1/oa/")):
        client = request.client.host if request.client else "unknown"
        key = request.headers.get("X-Actor-Id") or client
        if not limiter.allow(key):
            metrics.inc("rate_limited_total")
            return JSONResponse(
                status_code=429,
                content={
                    "code": "RATE_LIMITED",
                    "message": "请求过于频繁，请稍后再试",
                    "data": None,
                },
            )
    response = await call_next(request)
    metrics.inc("requests_total")
    if response.status_code >= 500:
        metrics.inc("requests_5xx_total")
    elif response.status_code >= 400:
        metrics.inc("requests_4xx_total")
    return response


@app.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics() -> str:
    return metrics.render()


@app.exception_handler(OaError)
def handle_oa_error(_: Request, exc: OaError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message, "data": None},
    )


@app.get("/")
def root() -> dict[str, str]:
    return {
        "service": settings.app_name,
        "version": __version__,
        "stage": "S3",
        "docs": "/docs",
        "health": "/health",
        "ready": "/ready",
    }
