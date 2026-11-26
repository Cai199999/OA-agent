"""Canonical 任务持久化：进程内 store 的 MySQL/SQLite 版本。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from flow_agent.persistence.db import get_session_factory
from flow_agent.persistence.models import CanonicalTaskRecord
from flow_agent.services.canonical_service import CanonicalTask


def _jsonable(value: Any) -> Any:
    if value is None:
        return None
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class SqlCanonicalTaskStore:
    def __init__(self, session_factory: sessionmaker[Session] | None = None) -> None:
        self.session_factory = session_factory or get_session_factory()

    def put(self, task: CanonicalTask) -> None:
        row = CanonicalTaskRecord(
            task_id=task.task_id,
            skill_id=task.skill_id,
            status=task.status,
            output_json=_jsonable(task.output),
            error_json=_jsonable(task.error),
            confirmation_json=_jsonable(task.confirmation),
            confirmation_token=task.confirmation_token,
            pending_json=_jsonable(task.pending),
            actor_id=task.actor_id,
            events_json=_jsonable(task.events) or [],
            expires_at=(
                task.expires_at.replace(tzinfo=None)
                if task.expires_at and task.expires_at.tzinfo
                else task.expires_at
            ),
            created_at=(
                task.created_at.replace(tzinfo=None)
                if task.created_at.tzinfo
                else task.created_at
            ),
            updated_at=(
                task.updated_at.replace(tzinfo=None)
                if task.updated_at.tzinfo
                else task.updated_at
            ),
        )
        with self.session_factory() as session:
            with session.begin():
                session.merge(row)

    def get(self, task_id: str) -> CanonicalTask | None:
        with self.session_factory() as session:
            row = session.get(CanonicalTaskRecord, task_id)
            return self._to_task(row) if row else None

    def find_by_token(self, token: str) -> CanonicalTask | None:
        with self.session_factory() as session:
            row = session.execute(
                select(CanonicalTaskRecord).where(
                    CanonicalTaskRecord.confirmation_token == token
                )
            ).scalar_one_or_none()
            return self._to_task(row) if row else None

    def _to_task(self, row: CanonicalTaskRecord) -> CanonicalTask:
        return CanonicalTask(
            task_id=row.task_id,
            skill_id=row.skill_id,
            status=row.status,
            output=row.output_json,
            error=row.error_json,
            confirmation=row.confirmation_json,
            confirmation_token=row.confirmation_token,
            pending=row.pending_json,
            actor_id=row.actor_id,
            created_at=_dt(row.created_at) or datetime.now(timezone.utc),
            updated_at=_dt(row.updated_at) or datetime.now(timezone.utc),
            expires_at=_dt(row.expires_at),
            events=list(row.events_json or []),
        )
