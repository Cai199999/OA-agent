"""基础看板：只读聚合。"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from flow_agent.persistence.db import get_session_factory
from flow_agent.persistence.models import (
    FieldEvidence,
    KnowledgeCard,
    OutboxEvent,
    Request,
    WorkflowNode,
)


class DashboardService:
    def __init__(self, session_factory: sessionmaker[Session] | None = None) -> None:
        self.session_factory = session_factory or get_session_factory()

    def summary(self) -> dict:
        with self.session_factory() as session:
            total = session.execute(select(func.count(Request.id))).scalar_one()
            by_status = dict(
                session.execute(
                    select(Request.status, func.count(Request.id)).group_by(
                        Request.status
                    )
                ).all()
            )
            by_form = dict(
                session.execute(
                    select(Request.form_type, func.count(Request.id)).group_by(
                        Request.form_type
                    )
                ).all()
            )
            pending_nodes = session.execute(
                select(func.count(WorkflowNode.id)).where(
                    WorkflowNode.status == "PENDING"
                )
            ).scalar_one()
            cards = session.execute(select(func.count(KnowledgeCard.id))).scalar_one()
            outbox_pending = session.execute(
                select(func.count(OutboxEvent.id)).where(
                    OutboxEvent.status == "PENDING"
                )
            ).scalar_one()
            evidence = session.execute(
                select(func.count(FieldEvidence.id))
            ).scalar_one()
        approved = by_status.get("APPROVED", 0)
        rejected = by_status.get("REJECTED", 0)
        decided = approved + rejected
        return {
            "requests": {
                "total": total,
                "byStatus": by_status,
                "byFormType": by_form,
            },
            "approvals": {
                "pendingNodes": pending_nodes,
                "approved": approved,
                "rejected": rejected,
                "successRate": round(approved / decided, 4) if decided else 0.0,
            },
            "knowledge": {
                "cards": cards,
                "evidenceRows": evidence,
            },
            "outbox": {
                "pending": outbox_pending,
            },
        }
