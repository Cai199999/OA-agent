"""FastAPI 应用装配。"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from flow_agent import __version__
from flow_agent.api.agent_card import router as agent_card_router
from flow_agent.api.canonical import router as canonical_router
from flow_agent.api.health import router as health_router
from flow_agent.api.oa import router as oa_router
from flow_agent.api.preview import router as preview_router
from flow_agent.common.errors import OaError
from flow_agent.config import get_settings

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=__version__,
    description="物业行业协同办公入口 Agent（S3）",
)

app.include_router(health_router)
app.include_router(oa_router)
app.include_router(agent_card_router)
app.include_router(canonical_router)
app.include_router(preview_router)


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
