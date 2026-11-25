"""单据服务：草稿、提交、查询、取消、审批、证据、幂等。

S3 只做业务服务与内部 HTTP；Canonical v1 / Agent Card 在 S5 接入。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from flow_agent.common.errors import OaError
from flow_agent.config import get_settings
from flow_agent.domain.common.enums import EvidenceSource, NodeStatus, RequestStatus
from flow_agent.domain.registry import get_domain
from flow_agent.persistence.db import get_session_factory
from flow_agent.persistence.models import (
    ApprovalAction,
    AuditLog,
    FieldEdit,
    FieldEvidence,
    Idempotency,
    Request,
    RequestField,
    ValidationResult,
    WorkflowNode,
    utcnow,
)
from flow_agent.preview.renderer import FORM_TITLES, preview_url, summary_for
from flow_agent.services.evidence import write_fields_and_evidence, write_validation
from flow_agent.services.notifier import Notifier
from flow_agent.services.numbering import NumberingService
from flow_agent.services.outbox import record_outbox

_STATUS_LABELS = {
    "APPROVED": "已通过",
    "REJECTED": "已驳回",
    "RETURNED": "已退回",
}

_LOAD_OPTIONS = (
    selectinload(Request.fields),
    selectinload(Request.evidences),
    selectinload(Request.validations),
    selectinload(Request.workflow_nodes),
    selectinload(Request.approval_actions),
    selectinload(Request.field_edits),
    selectinload(Request.attachments),
)


def _hash(actor_id: str, payload: dict, context: dict) -> str:
    raw = json.dumps(
        {"actor": actor_id, "payload": payload, "context": context},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class RequestService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        numbering: NumberingService | None = None,
        notifier: Notifier | None = None,
    ) -> None:
        self.session_factory = session_factory or get_session_factory()
        self.numbering = numbering or NumberingService()
        self.notifier = notifier or Notifier()

    # ---------- 草稿 ----------

    def create_draft(
        self,
        draft: Any,
        context: Any,
        actor_id: str,
        *,
        form_type: str = "LEAVE",
    ) -> dict[str, Any]:
        domain = get_domain(form_type)
        report = domain.validate(draft, context)
        payload = draft.model_dump(mode="json")
        context_json = context.model_dump(mode="json")
        draft_no = f"DRF-{uuid.uuid4().hex[:16]}"

        with self.session_factory() as session:
            with session.begin():
                request = Request(
                    draft_no=draft_no,
                    request_no=None,
                    form_type=domain.form_type,
                    status=RequestStatus.DRAFT.value,
                    applicant_actor_id=actor_id,
                    applicant_employee_no=context.binding.employee_no,
                    dept_id=context.binding.dept_id,
                    project_id=context.binding.project_id,
                    current_node_seq=0,
                    payload_json=payload,
                    context_json=context_json,
                    approval_chain_json=[
                        node.model_dump() for node in report.approval_chain
                    ],
                    request_hash=_hash(actor_id, payload, context_json),
                )
                session.add(request)
                session.flush()
                write_fields_and_evidence(session, request, draft, context, report)
                write_validation(session, request, report)
                self._audit(session, request, actor_id, "CREATE_DRAFT", draft_no)
                return self._view_fresh(session, request.id)

    def edit_draft(
        self, key: str, edits: dict[str, Any], actor_id: str
    ) -> dict[str, Any]:
        """人工修改草稿：记录改前/改后、写 HUMAN 证据、重新校验。"""

        if not edits:
            raise OaError("NO_EDITS", "没有需要修改的字段", 400)

        with self.session_factory() as session:
            with session.begin():
                request = self._get(session, key)
                if request.applicant_actor_id != actor_id:
                    raise OaError("FORBIDDEN", "只有申请人可以修改草稿", 403)
                if request.status not in {
                    RequestStatus.DRAFT.value,
                    RequestStatus.RETURNED.value,
                }:
                    raise OaError(
                        "INVALID_STATUS",
                        f"当前状态不可修改：{request.status}",
                        409,
                    )
                domain = get_domain(request.form_type)
                allowed = set(domain.draft_model.model_fields)
                unknown = [field for field in edits if field not in allowed]
                if unknown:
                    raise OaError(
                        "FIELD_NOT_EDITABLE", "不可修改字段：" + ",".join(unknown), 400
                    )

                payload = dict(request.payload_json)
                changed: list[str] = []
                for field, value in edits.items():
                    if payload.get(field) == value:
                        continue
                    changed.append(field)
                    payload[field] = value
                if not changed:
                    return self._view_fresh(session, request.id)

                draft = domain.draft_model.model_validate(payload)
                context = domain.context_model.model_validate(request.context_json)
                report = domain.validate(draft, context)
                request.payload_json = draft.model_dump(mode="json")
                request.request_hash = _hash(
                    actor_id, request.payload_json, request.context_json
                )
                request.approval_chain_json = [
                    node.model_dump() for node in report.approval_chain
                ]

                # RequestField 仍然保存旧值，先读出 original，再更新当前值。
                for field in changed:
                    row = session.execute(
                        select(RequestField).where(
                            RequestField.request_id == request.id,
                            RequestField.field_name == field,
                        )
                    ).scalar_one_or_none()
                    original_value = row.field_value if row is not None else None
                    edited_value = request.payload_json.get(field)
                    if row is None:
                        session.add(
                            RequestField(
                                request_id=request.id,
                                field_name=field,
                                field_value=edited_value,
                                ordinal=99,
                            )
                        )
                    else:
                        row.field_value = edited_value
                    session.add(
                        FieldEdit(
                            request_id=request.id,
                            field_name=field,
                            original_value=original_value,
                            edited_value=edited_value,
                            edited_by=actor_id,
                        )
                    )
                    session.add(
                        FieldEvidence(
                            request_id=request.id,
                            field_name=field,
                            source_type=EvidenceSource.HUMAN.value,
                            source_ref=actor_id,
                            value_text=json.dumps(edited_value, ensure_ascii=False),
                            confidence=1.0,
                        )
                    )

                session.execute(
                    delete(ValidationResult).where(
                        ValidationResult.request_id == request.id
                    )
                )
                write_validation(session, request, report)
                self._audit(
                    session,
                    request,
                    actor_id,
                    "EDIT_DRAFT",
                    ",".join(changed),
                )
                return self._view_fresh(session, request.id)

    # ---------- 提交 ----------

    def submit(
        self,
        key: str,
        client_task_id: str,
        *,
        confirmed: bool,
    ) -> dict[str, Any]:
        if not confirmed:
            raise OaError(
                "NEED_CONFIRMATION",
                "写操作必须由用户确认；确认前不进入审批",
                409,
            )
        if not client_task_id:
            raise OaError("CLIENT_TASK_ID_REQUIRED", "缺少 clientTaskId", 400)

        error: OaError | None = None
        view: dict[str, Any] | None = None
        with self.session_factory() as session:
            with session.begin():
                request = self._get(session, key)

                existing = session.execute(
                    select(Idempotency).where(
                        Idempotency.idempotency_key == client_task_id
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    if existing.request_hash != request.request_hash:
                        raise OaError(
                            "IDEMPOTENCY_CONFLICT",
                            "同一幂等键对应不同单据内容",
                            409,
                        )
                    view = self._view(self._get_by_id(session, existing.request_id))
                else:
                    if request.status not in {
                        RequestStatus.DRAFT.value,
                        RequestStatus.RETURNED.value,
                    }:
                        raise OaError(
                            "INVALID_STATUS",
                            f"当前状态不可提交：{request.status}",
                            409,
                        )
                    domain = get_domain(request.form_type)
                    draft = domain.draft_model.model_validate(request.payload_json)
                    context = domain.context_model.model_validate(request.context_json)
                    report = domain.validate(draft, context)
                    if report.blocking:
                        session.execute(
                            delete(ValidationResult).where(
                                ValidationResult.request_id == request.id
                            )
                        )
                        write_validation(session, request, report)
                        error = OaError(
                            "RULE_REJECTED",
                            "规则校验未通过，不能提交",
                            422,
                        )
                    else:
                        if request.request_no is None:
                            request.request_no = self.numbering.next_request_no(
                                session,
                                context.now.date(),
                                prefix=domain.request_prefix,
                            )
                        request.status = RequestStatus.PENDING_APPROVAL.value
                        request.submitted_at = utcnow()
                        request.current_node_seq = 1
                        request.approval_chain_json = [
                            node.model_dump() for node in report.approval_chain
                        ]
                        # 退回后重提：重置审批节点，保留历史动作。
                        session.execute(
                            delete(WorkflowNode).where(
                                WorkflowNode.request_id == request.id
                            )
                        )
                        for node in report.approval_chain:
                            session.add(
                                WorkflowNode(
                                    request_id=request.id,
                                    seq=node.seq,
                                    role=node.role,
                                    actor_id=node.actor_id,
                                    status=NodeStatus.PENDING.value,
                                )
                            )
                        session.add(
                            ApprovalAction(
                                request_id=request.id,
                                node_seq=0,
                                actor_id=request.applicant_actor_id,
                                action="SUBMIT",
                            )
                        )
                        session.add(
                            Idempotency(
                                idempotency_key=client_task_id,
                                request_id=request.id,
                                request_hash=request.request_hash,
                            )
                        )
                        self._audit(
                            session,
                            request,
                            request.applicant_actor_id,
                            "SUBMIT",
                            request.request_no,
                        )
                        record_outbox(
                            session,
                            "request.submitted",
                            "request",
                            str(request.id),
                            {
                                "requestNo": request.request_no,
                                "formType": request.form_type,
                            },
                        )
                        view = self._view_fresh(session, request.id)

        if error is not None:
            raise error
        if view is None:
            raise OaError("INTERNAL", "提交未产生结果", 500)
        if view.get("status") == RequestStatus.PENDING_APPROVAL.value:
            self._notify_todo(view)
        return view

    # ---------- 查询 ----------

    def get(self, key: str) -> dict[str, Any]:
        with self.session_factory() as session:
            return self._view(self._get(session, key))

    def list_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = (
                session.execute(
                    select(Request)
                    .options(*_LOAD_OPTIONS)
                    .order_by(Request.id.desc())
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            return [self._view(row) for row in rows]

    def list_my_requests(self, actor_id: str) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = (
                session.execute(
                    select(Request)
                    .options(*_LOAD_OPTIONS)
                    .where(Request.applicant_actor_id == actor_id)
                    .order_by(Request.id.desc())
                )
                .scalars()
                .all()
            )
            return [self._view(row) for row in rows]

    def list_todos(self, actor_id: str) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = (
                session.execute(
                    select(Request)
                    .join(WorkflowNode)
                    .options(*_LOAD_OPTIONS)
                    .where(
                        WorkflowNode.actor_id == actor_id,
                        WorkflowNode.status == NodeStatus.PENDING.value,
                        WorkflowNode.seq == Request.current_node_seq,
                        Request.status == RequestStatus.PENDING_APPROVAL.value,
                    )
                    .order_by(Request.id.desc())
                )
                .scalars()
                .all()
            )
            return [self._view(row) for row in rows]

    # ---------- 取消 / 审批 ----------

    def cancel(
        self, key: str, actor_id: str, comment: str | None = None
    ) -> dict[str, Any]:
        with self.session_factory() as session:
            with session.begin():
                request = self._get(session, key)
                if request.applicant_actor_id != actor_id:
                    raise OaError("FORBIDDEN", "只有申请人可以取消", 403)
                if request.status not in {
                    RequestStatus.DRAFT.value,
                    RequestStatus.PENDING_APPROVAL.value,
                    RequestStatus.RETURNED.value,
                }:
                    raise OaError(
                        "INVALID_STATUS",
                        f"当前状态不可取消：{request.status}",
                        409,
                    )
                request.status = RequestStatus.CANCELLED.value
                request.closed_at = utcnow()
                session.add(
                    ApprovalAction(
                        request_id=request.id,
                        node_seq=request.current_node_seq,
                        actor_id=actor_id,
                        action="CANCEL",
                        comment=comment,
                    )
                )
                self._audit(session, request, actor_id, "CANCEL", comment)
                return self._view_fresh(session, request.id)

    def approve(
        self, request_no: str, actor_id: str, comment: str | None = None
    ) -> dict[str, Any]:
        return self._act(request_no, actor_id, "APPROVE", comment)

    def reject(
        self, request_no: str, actor_id: str, comment: str | None = None
    ) -> dict[str, Any]:
        if not comment:
            raise OaError("COMMENT_REQUIRED", "驳回必须填写意见", 400)
        return self._act(request_no, actor_id, "REJECT", comment)

    def return_for_revision(
        self, request_no: str, actor_id: str, comment: str | None = None
    ) -> dict[str, Any]:
        if not comment:
            raise OaError("COMMENT_REQUIRED", "退回必须填写意见", 400)
        return self._act(request_no, actor_id, "RETURN", comment)

    def _act(
        self, request_no: str, actor_id: str, action: str, comment: str | None
    ) -> dict[str, Any]:
        with self.session_factory() as session:
            with session.begin():
                request = self._get(session, request_no)
                if request.status != RequestStatus.PENDING_APPROVAL.value:
                    raise OaError(
                        "INVALID_STATUS",
                        f"当前状态不可审批：{request.status}",
                        409,
                    )
                node = next(
                    (
                        item
                        for item in request.workflow_nodes
                        if item.seq == request.current_node_seq
                    ),
                    None,
                )
                if node is None:
                    raise OaError("NODE_NOT_FOUND", "当前审批节点不存在", 409)
                if node.actor_id != actor_id:
                    raise OaError("FORBIDDEN", "不是当前节点审批人", 403)

                node.status = {
                    "APPROVE": NodeStatus.APPROVED.value,
                    "REJECT": NodeStatus.REJECTED.value,
                    "RETURN": NodeStatus.RETURNED.value,
                }[action]
                node.comment = comment
                node.acted_at = utcnow()

                if action == "APPROVE":
                    next_node = next(
                        (
                            item
                            for item in request.workflow_nodes
                            if item.seq == request.current_node_seq + 1
                        ),
                        None,
                    )
                    if next_node is None:
                        request.status = RequestStatus.APPROVED.value
                        request.approved_at = utcnow()
                    else:
                        request.current_node_seq = next_node.seq
                elif action == "REJECT":
                    request.status = RequestStatus.REJECTED.value
                    request.closed_at = utcnow()
                else:
                    request.status = RequestStatus.RETURNED.value

                session.add(
                    ApprovalAction(
                        request_id=request.id,
                        node_seq=node.seq,
                        actor_id=actor_id,
                        action=action,
                        comment=comment,
                    )
                )
                self._audit(session, request, actor_id, action, comment)
                record_outbox(
                    session,
                    "request.decided",
                    "request",
                    str(request.id),
                    {
                        "status": request.status,
                        "requestNo": request.request_no,
                        "comment": comment,
                    },
                )
                view = self._view_fresh(session, request.id)
        self._notify_decision(view, comment)
        return view

    # ---------- 通知 ----------

    def _notify_todo(self, view: dict[str, Any]) -> None:
        """通知当前审批节点；多级审批每进入下一节点都发一条。"""

        request_no = view.get("requestNo")
        current_seq = view.get("currentNodeSeq") or 1
        if not request_no:
            return
        node = next(
            (
                item
                for item in view.get("workflow") or []
                if item.get("seq") == current_seq
            ),
            None,
        )
        if node is None or not node.get("actorId"):
            return
        title = FORM_TITLES.get(view.get("formType") or "LEAVE", "OA 单据")
        self.notifier.send(
            recipient_actor_id=node["actorId"],
            title=f"OA 待办：{title}",
            content=f"单据 {request_no} 等待您审批：{summary_for(view)}",
            link_url=(
                f"{get_settings().preview_base_url}/workbench"
                f"?actorId={node['actorId']}"
            ),
            dedup_key=f"oa:submitted:{request_no}:{current_seq}",
            category="OA_TODO",
            biz_type="OA_REQUEST",
            biz_id=request_no,
        )

    def _notify_decision(self, view: dict[str, Any], comment: str | None) -> None:
        """中段通过时通知下一审批人；终态/退回时通知申请人。"""

        request_no = view.get("requestNo")
        status = view.get("status")
        if not request_no:
            return
        if status == RequestStatus.PENDING_APPROVAL.value:
            self._notify_todo(view)
            return
        label = _STATUS_LABELS.get(status or "")
        if not label:
            return
        title = FORM_TITLES.get(view.get("formType") or "LEAVE", "OA 单据")
        content = f"单据 {request_no} {label}。"
        if comment:
            content += f"审批意见：{comment}"
        self.notifier.send(
            recipient_actor_id=view.get("applicantActorId") or "",
            title=f"OA 审批结果：{title}",
            content=content,
            link_url=preview_url(request_no, "requests"),
            dedup_key=f"oa:decided:{request_no}:{status}",
            category="OA_RESULT",
            biz_type="OA_REQUEST",
            biz_id=request_no,
        )

    # ---------- 内部 ----------

    def _get(self, session: Session, key: str) -> Request:
        request = session.execute(
            select(Request)
            .options(*_LOAD_OPTIONS)
            .where(or_(Request.request_no == key, Request.draft_no == key))
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if request is None:
            raise OaError("NOT_FOUND", f"单据不存在：{key}", 404)
        return request

    def _get_by_id(self, session: Session, request_id: int) -> Request:
        request = session.execute(
            select(Request)
            .options(*_LOAD_OPTIONS)
            .where(Request.id == request_id)
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if request is None:
            raise OaError("NOT_FOUND", "单据不存在", 404)
        return request

    def _view_fresh(self, session: Session, request_id: int) -> dict[str, Any]:
        """先 flush 再重新加载关系，确保新写入的字段/证据/节点可见。"""

        session.flush()
        return self._view(self._get_by_id(session, request_id))

    def _audit(
        self,
        session: Session,
        request: Request | None,
        actor_id: str,
        action: str,
        detail: str | None,
    ) -> None:
        session.add(
            AuditLog(
                request_id=request.id if request else None,
                actor_id=actor_id,
                action=action,
                detail_json={"detail": detail} if detail else None,
            )
        )

    def _view(self, request: Request) -> dict[str, Any]:
        submittable = not any(
            item.severity == "BLOCK" and not item.ok for item in request.validations
        )
        return {
            "draftNo": request.draft_no,
            "requestNo": request.request_no,
            "formType": request.form_type,
            "status": request.status,
            "applicantActorId": request.applicant_actor_id,
            "currentNodeSeq": request.current_node_seq,
            "submittable": submittable,
            "fields": {item.field_name: item.field_value for item in request.fields},
            "evidence": [
                {
                    "fieldName": item.field_name,
                    "sourceType": item.source_type,
                    "sourceRef": item.source_ref,
                    "value": item.value_text,
                    "confidence": item.confidence,
                }
                for item in request.evidences
            ],
            "validation": [
                {
                    "ruleCode": item.rule_code,
                    "severity": item.severity,
                    "ok": item.ok,
                    "message": item.message,
                    "field": item.field_name,
                }
                for item in request.validations
            ],
            "approvalChain": request.approval_chain_json or [],
            "workflow": [
                {
                    "seq": item.seq,
                    "role": item.role,
                    "actorId": item.actor_id,
                    "status": item.status,
                    "comment": item.comment,
                    "actedAt": _iso(item.acted_at),
                }
                for item in request.workflow_nodes
            ],
            "actions": [
                {
                    "nodeSeq": item.node_seq,
                    "actorId": item.actor_id,
                    "action": item.action,
                    "comment": item.comment,
                    "createdAt": _iso(item.created_at),
                }
                for item in request.approval_actions
            ],
            "edits": [
                {
                    "fieldName": item.field_name,
                    "originalValue": item.original_value,
                    "editedValue": item.edited_value,
                    "editedBy": item.edited_by,
                    "createdAt": _iso(item.created_at),
                }
                for item in request.field_edits
            ],
            "attachments": [
                {
                    "attachmentNo": item.attachment_no,
                    "fileName": item.file_name,
                    "contentType": item.content_type,
                    "sizeBytes": item.size_bytes,
                    "sha256": item.sha256,
                    "downloadUrl": f"/workbench/attachments/{item.attachment_no}",
                }
                for item in request.attachments
            ],
            "createdAt": _iso(request.created_at),
            "submittedAt": _iso(request.submitted_at),
            "approvedAt": _iso(request.approved_at),
            "closedAt": _iso(request.closed_at),
        }
