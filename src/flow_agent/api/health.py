"""健康与就绪检查。

/health：进程存活，不依赖外部资源。
/ready：数据库可用；Redis/MinIO 在启用前不参与就绪判断。
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Response, status

from flow_agent.config import get_settings
from flow_agent.persistence.db import check_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "UP",
        "service": settings.app_name,
        "env": settings.app_env,
        "time": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/ready")
def ready(response: Response) -> dict[str, object]:
    ok, detail = check_db()
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "DOWN",
            "checks": {"db": "DOWN"},
            "detail": detail,
        }
    return {
        "status": "UP",
        "checks": {"db": "UP"},
    }
