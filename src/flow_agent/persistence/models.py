"""P1 持久化模型：单据、字段、证据、校验、审批、审计、幂等、编号。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    """MySQL 存 naive UTC，避免时区列在不同驱动下行为不一致。"""

    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Request(Base):
    __tablename__ = "fa_request"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    draft_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    request_no: Mapped[str | None] = mapped_column(
        String(40), unique=True, index=True, nullable=True
    )
    form_type: Mapped[str] = mapped_column(String(16), default="LEAVE")
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", index=True)
    applicant_actor_id: Mapped[str] = mapped_column(String(64), index=True)
    applicant_employee_no: Mapped[str] = mapped_column(String(64))
    dept_id: Mapped[str] = mapped_column(String(64))
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    current_node_seq: Mapped[int] = mapped_column(Integer, default=0)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    context_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    approval_chain_json: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON, nullable=True
    )
    request_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    fields: Mapped[list[RequestField]] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="RequestField.ordinal",
    )
    evidences: Mapped[list[FieldEvidence]] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
    )
    validations: Mapped[list[ValidationResult]] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
    )
    workflow_nodes: Mapped[list[WorkflowNode]] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="WorkflowNode.seq",
    )
    approval_actions: Mapped[list[ApprovalAction]] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="ApprovalAction.id",
    )
    field_edits: Mapped[list[FieldEdit]] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="FieldEdit.id",
    )
    attachments: Mapped[list[Attachment]] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="Attachment.id",
    )


class RequestField(Base):
    __tablename__ = "fa_request_field"
    __table_args__ = (UniqueConstraint("request_id", "field_name", name="uk_field"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("fa_request.id", ondelete="CASCADE"), index=True
    )
    field_name: Mapped[str] = mapped_column(String(64))
    field_value: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    ordinal: Mapped[int] = mapped_column(Integer, default=0)

    request: Mapped[Request] = relationship(back_populates="fields")


class FieldEvidence(Base):
    __tablename__ = "fa_field_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("fa_request.id", ondelete="CASCADE"), index=True
    )
    field_name: Mapped[str] = mapped_column(String(64), index=True)
    source_type: Mapped[str] = mapped_column(String(16))
    source_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    request: Mapped[Request] = relationship(back_populates="evidences")


class ValidationResult(Base):
    __tablename__ = "fa_validation_result"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("fa_request.id", ondelete="CASCADE"), index=True
    )
    rule_code: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[str] = mapped_column(String(16))
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    message: Mapped[str] = mapped_column(String(512))
    field_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    request: Mapped[Request] = relationship(back_populates="validations")


class WorkflowNode(Base):
    __tablename__ = "fa_workflow_node"
    __table_args__ = (UniqueConstraint("request_id", "seq", name="uk_node_seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("fa_request.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(64))
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    comment: Mapped[str | None] = mapped_column(String(512), nullable=True)
    acted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    request: Mapped[Request] = relationship(back_populates="workflow_nodes")


class ApprovalAction(Base):
    __tablename__ = "fa_approval_action"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("fa_request.id", ondelete="CASCADE"), index=True
    )
    node_seq: Mapped[int] = mapped_column(Integer, default=0)
    actor_id: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(16), index=True)
    comment: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    request: Mapped[Request] = relationship(back_populates="approval_actions")


class FieldEdit(Base):
    __tablename__ = "fa_field_edit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("fa_request.id", ondelete="CASCADE"), index=True
    )
    field_name: Mapped[str] = mapped_column(String(64), index=True)
    original_value: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    edited_value: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    edited_by: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    request: Mapped[Request] = relationship(back_populates="field_edits")


class AuditLog(Base):
    __tablename__ = "fa_audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("fa_request.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_id: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(32), index=True)
    detail_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Idempotency(Base):
    __tablename__ = "fa_idempotency"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("fa_request.id", ondelete="CASCADE"), index=True
    )
    request_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class NumberSeq(Base):
    __tablename__ = "fa_number_seq"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    seq_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    next_seq: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class UserBinding(Base):
    __tablename__ = "fa_user_binding"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    employee_no: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(64))
    dept_id: Mapped[str] = mapped_column(String(64))
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    position_id: Mapped[str] = mapped_column(String(64))
    approver_actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dept_head_actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hr_actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hr_head_actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    leader_actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    clearance: Mapped[str] = mapped_column(String(16), default="INTERNAL")
    business_roles_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class CanonicalTaskRecord(Base):
    """Canonical v1 任务快照；进程重启后仍可查询/确认。"""

    __tablename__ = "fa_canonical_task"

    task_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    skill_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", index=True)
    output_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    confirmation_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )
    confirmation_token: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )
    pending_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    events_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class Attachment(Base):
    """附件元数据；文件本体在 MinIO bucket `flow-agent`。"""

    __tablename__ = "fa_attachment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    attachment_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    draft_no: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    request_no: Mapped[str | None] = mapped_column(
        String(40), nullable=True, index=True
    )
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("fa_request.id", ondelete="SET NULL"), nullable=True, index=True
    )
    uploader_actor_id: Mapped[str] = mapped_column(String(64), index=True)
    file_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(128))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    object_key: Mapped[str] = mapped_column(String(512), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    request: Mapped[Request | None] = relationship(back_populates="attachments")


class OutboxEvent(Base):
    __tablename__ = "fa_outbox_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    aggregate_type: Mapped[str] = mapped_column(String(32))
    aggregate_id: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class KnowledgeCard(Base):
    __tablename__ = "fa_knowledge_card"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    card_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    form_type: Mapped[str] = mapped_column(String(16), index=True)
    title: Mapped[str] = mapped_column(String(256))
    summary: Mapped[str] = mapped_column(String(512))
    outcome: Mapped[str] = mapped_column(String(32), index=True)
    content: Mapped[str] = mapped_column(Text)
    keywords_json: Mapped[list[str]] = mapped_column(JSON)
    source_request_id: Mapped[int] = mapped_column(
        ForeignKey("fa_request.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_event_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LlmUsage(Base):
    __tablename__ = "fa_llm_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("fa_request.id", ondelete="SET NULL"), nullable=True, index=True
    )
    model: Mapped[str] = mapped_column(String(64))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_cny: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


Index("ix_fa_request_status_applicant", Request.status, Request.applicant_actor_id)
Index("ix_fa_workflow_actor_status", WorkflowNode.actor_id, WorkflowNode.status)
