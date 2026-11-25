"""FastAPI 应用装配。"""

from __future__ import annotations

from fastapi import FastAPI

from flow_agent import __version__
from flow_agent.api.health import router as health_router
from flow_agent.config import get_settings

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=__version__,
    description="物业行业协同办公入口 Agent（S0 骨架）",
)

app.include_router(health_router)


@app.get("/")
def root() -> dict[str, str]:
    return {
        "service": settings.app_name,
        "version": __version__,
        "stage": "S0",
        "docs": "/docs",
        "health": "/health",
        "ready": "/ready",
    }
