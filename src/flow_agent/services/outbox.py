"""Outbox 事件与本地幂等消费者。

S7 先用 MySQL outbox + 本地 worker 保证可靠；Redis Stream/Kafka 作为后续适配。
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from flow_agent.persistence.db import get_session_factory
from flow_agent.persistence.models import (
    KnowledgeCard,
    OutboxEvent,
    Request,
    utcnow,
)


def record_outbox(
    session: Session,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    payload: dict[str, Any],
) -> OutboxEvent:
    event = OutboxEvent(
        event_id=f"evt_{uuid.uuid4().hex}",
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload_json=payload,
        status="PENDING",
    )
    session.add(event)
    return event


def _keywords(fields: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for value in fields.values():
        if value in (None, "", [], False):
            continue
        text = (
            json.dumps(value, ensure_ascii=False)
            if not isinstance(value, str)
            else value
        )
        if text not in values:
            values.append(text[:80])
    return values[:12]


class OutboxWorker:
    def __init__(self, session_factory: sessionmaker[Session] | None = None) -> None:
        self.session_factory = session_factory or get_session_factory()

    def process_once(self, limit: int = 50) -> dict[str, int]:
        processed = 0
        skipped = 0
        failed = 0
        with self.session_factory() as session:
            with session.begin():
                events = (
                    session.execute(
                        select(OutboxEvent)
                        .where(OutboxEvent.status == "PENDING")
                        .order_by(OutboxEvent.id)
                        .limit(limit)
                        .with_for_update(skip_locked=True)
                    )
                    .scalars()
                    .all()
                )
                for event in events:
                    try:
                        handled = self._handle(session, event)
                        if handled:
                            processed += 1
                        else:
                            skipped += 1
                        event.status = "PROCESSED"
                        event.processed_at = utcnow()
                    except Exception as exc:  # noqa: BLE001
                        failed += 1
                        event.attempts += 1
                        event.last_error = str(exc)[:500]
                        event.status = "FAILED" if event.attempts >= 3 else "PENDING"
        return {"processed": processed, "skipped": skipped, "failed": failed}

    def _handle(self, session: Session, event: OutboxEvent) -> bool:
        if event.event_type != "request.decided":
            return False
        request = session.get(Request, int(event.aggregate_id))
        if request is None:
            return False
        if request.status not in {"APPROVED", "REJECTED", "RETURNED"}:
            return False
        existing = session.execute(
            select(KnowledgeCard).where(KnowledgeCard.source_event_id == event.event_id)
        ).scalar_one_or_none()
        if existing is not None:
            return True
        payload = event.payload_json or {}
        comment = payload.get("comment") or ""
        fields = {item.field_name: item.field_value for item in request.fields}
        card = KnowledgeCard(
            card_id=f"kb_{uuid.uuid4().hex}",
            form_type=request.form_type,
            title=f"{request.form_type} / {request.request_no or request.draft_no} / {request.status}",
            summary=payload.get("summary")
            or f"{request.form_type} 单据 {request.request_no or request.draft_no} 审批结果 {request.status}",
            outcome=request.status,
            content=json.dumps(
                {
                    "fields": fields,
                    "comment": comment,
                    "validation": [
                        {
                            "rule": item.rule_code,
                            "ok": item.ok,
                            "message": item.message,
                        }
                        for item in request.validations
                    ],
                },
                ensure_ascii=False,
            ),
            keywords_json=_keywords(fields),
            source_request_id=request.id,
            source_event_id=event.event_id,
        )
        session.add(card)
        session.flush()
        return True


def run_once(limit: int = 50) -> dict[str, int]:
    return OutboxWorker().process_once(limit)


if __name__ == "__main__":
    print(run_once())
