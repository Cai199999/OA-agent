"""Canonical v1 任务服务：把 OA 能力包装成底座可调用的任务契约。

任务状态在进程内保存，适合 S5 联调；生产化应落 Redis/MySQL。
"""

from __future__ import annotations

import secrets
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable

from flow_agent.common.errors import OaError
from flow_agent.domain.archive.rules import validate_archive
from flow_agent.domain.archive.schema import ArchiveContext, ArchiveDraft
from flow_agent.domain.common.enums import (
    DocType,
    FormType,
    LeaveType,
    SecurityLevel,
    SealType,
)
from flow_agent.domain.leave.rules import validate_leave
from flow_agent.domain.leave.schema import LeaveContext, LeaveDraft
from flow_agent.domain.matter.rules import blocking_fields as matter_blocking_fields
from flow_agent.domain.matter.rules import validate_matter
from flow_agent.domain.matter.schema import MatterContext, MatterDraft, MatterNumbering
from flow_agent.domain.meeting.rules import validate_meeting
from flow_agent.domain.meeting.schema import MeetingContext, MeetingDraft, MeetingRoom
from flow_agent.domain.notice.rules import validate_notice
from flow_agent.domain.notice.schema import NoticeContext, NoticeDraft
from flow_agent.domain.purchase.rules import validate_purchase
from flow_agent.domain.purchase.schema import PurchaseContext, PurchaseDraft
from flow_agent.domain.seal.rules import validate_seal
from flow_agent.domain.seal.schema import SealContext, SealDraft
from flow_agent.eval.dataset import (
    ExpectedForm,
    ExpectedLeave,
    ExpectedMatter,
    GenericCase,
    LeaveCase,
    MatterCase,
)
from flow_agent.extraction.leave import LeaveExtractor, Prediction
from flow_agent.extraction.matter import MatterExtractor
from flow_agent.extraction.p2 import P2Extractor, postprocess_p2
from flow_agent.extraction.p3 import P3Extractor, postprocess_p3
from flow_agent.extraction.postprocess import postprocess_matter, postprocess_prediction
from flow_agent.generation.clarify import questions_for
from flow_agent.preview.renderer import FORM_TITLES, preview_url, summary_for
from flow_agent.retrieval.service import RetrievalService
from flow_agent.services.dashboard import DashboardService
from flow_agent.services.directory import DirectoryService
from flow_agent.services.identity import IdentityService
from flow_agent.services.request_service import RequestService

_CONFIRM_TTL_SECONDS = 600


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


@dataclass
class CanonicalTask:
    task_id: str
    status: str = "PENDING"
    output: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    confirmation: dict[str, Any] | None = None
    confirmation_token: str | None = None
    pending: dict[str, Any] | None = None
    actor_id: str | None = None
    skill_id: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime | None = None
    events: list[dict[str, Any]] = field(default_factory=list)

    def add_event(self, status: str, payload: dict[str, Any] | None = None) -> None:
        self.events.append(
            {
                "seq": len(self.events) + 1,
                "type": "STATUS_CHANGED",
                "status": status,
                "payload": payload or {},
                "createdAt": _iso(self.updated_at),
            }
        )


class CanonicalTaskStore:
    def __init__(self) -> None:
        self._tasks: dict[str, CanonicalTask] = {}
        self._lock = threading.Lock()

    def put(self, task: CanonicalTask) -> None:
        with self._lock:
            self._tasks[task.task_id] = task

    def get(self, task_id: str) -> CanonicalTask | None:
        with self._lock:
            return self._tasks.get(task_id)

    def find_by_token(self, token: str) -> CanonicalTask | None:
        with self._lock:
            for task in self._tasks.values():
                if task.confirmation_token == token:
                    return task
        return None


class CanonicalService:
    def __init__(
        self,
        request_service: RequestService | None = None,
        extractor_factory: Callable[[], Any] | None = None,
        matter_extractor_factory: Callable[[], Any] | None = None,
        p2_extractor_factory: Callable[[str], Any] | None = None,
        p3_extractor_factory: Callable[[str], Any] | None = None,
        retrieval_service: RetrievalService | None = None,
        store: CanonicalTaskStore | None = None,
        identity_service: IdentityService | None = None,
    ) -> None:
        self.request_service = request_service or RequestService()
        self.identity = identity_service or IdentityService(
            self.request_service.session_factory
        )
        self.extractor_factory = extractor_factory or LeaveExtractor
        self.matter_extractor_factory = matter_extractor_factory or MatterExtractor
        self.p2_extractor_factory = p2_extractor_factory or (
            lambda domain: P2Extractor(domain)
        )
        self.p3_extractor_factory = p3_extractor_factory or (
            lambda domain: P3Extractor(domain)
        )
        self.retrieval = retrieval_service or RetrievalService(
            session_factory=self.request_service.session_factory
        )
        self.store = store or CanonicalTaskStore()
        self._extractor: Any | None = None
        self._matter_extractor: Any | None = None
        self._p2_extractors: dict[str, Any] = {}
        self._p3_extractors: dict[str, Any] = {}
        self._client_tasks: dict[str, str] = {}

    # ---------- 发现 ----------

    def card(self) -> dict[str, Any]:
        return {
            "agentId": "oa-entry-agent",
            "name": "协同办公入口 Agent",
            "description": "请假、公文/事项入口：抽取、规则校验、确认、审批、证据",
            "version": "1.1.0",
            "protocol": "agent-task-v1",
            "protocolVersion": "1.0",
            "a2aCompatibility": "canonical-http",
            "capabilities": _CAPABILITIES,
            "skills": _SKILLS,
            "endpoints": {
                "health": "/health",
                "ready": "/ready",
                "tasks": "/agent/v1/tasks",
                "manifest": "/agent/v1/manifest",
            },
            "features": {
                "cancel": True,
                "asyncDurability": "memory",
                "confirmation": True,
                "streaming": False,
                "idempotency": True,
            },
            "permissions": _PERMISSIONS,
        }

    def manifest(self) -> dict[str, Any]:
        return {
            "agentId": "oa-entry-agent",
            "name": "协同办公入口 Agent",
            "version": "1.1.0",
            "protocol": "agent-task-v1",
            "capabilities": _CAPABILITIES,
            "skills": _SKILLS,
            "selection": {
                "strategy": "skill-first",
                "fallback": "single-capability",
            },
            "forms": {
                "personalInfo": {
                    "version": "v1",
                    "title": "OA 办公身份",
                    "getCapability": "oa.profile.get",
                    "updateCapability": "oa.profile.bind",
                    "fields": [
                        {
                            "name": "employee_no",
                            "label": "工号",
                            "type": "string",
                            "required": True,
                        },
                        {
                            "name": "display_name",
                            "label": "姓名",
                            "type": "string",
                            "required": True,
                        },
                        {
                            "name": "dept_id",
                            "label": "部门",
                            "type": "string",
                            "required": True,
                        },
                        {
                            "name": "position_id",
                            "label": "岗位",
                            "type": "string",
                            "required": True,
                        },
                        {
                            "name": "approver_actor_id",
                            "label": "直属审批人",
                            "type": "string",
                            "required": True,
                        },
                        {
                            "name": "project_id",
                            "label": "项目",
                            "type": "string",
                            "required": False,
                        },
                    ],
                }
            },
        }

    # ---------- 任务 ----------

    def execute(
        self,
        task_type: str,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None = None,
        trace_id: str | None = None,
        skill_id: str | None = None,
    ) -> dict[str, Any]:
        if client_task_id and client_task_id in self._client_tasks:
            existing = self.store.get(self._client_tasks[client_task_id])
            if existing is not None:
                return self._view(existing)

        if skill_id:
            skill = _SKILL_MAP.get(skill_id)
            if skill is None:
                raise OaError("SKILL_NOT_FOUND", f"未知 Skill：{skill_id}", 404)
            if task_type not in skill["capabilityIds"]:
                raise OaError(
                    "SKILL_TASK_MISMATCH",
                    f"taskType {task_type} 不属于 Skill {skill_id}",
                    400,
                )

        handler = {
            "oa.request.draft": self._draft,
            "oa.matter.draft": self._matter_draft,
            "oa.meeting.draft": lambda *args: self._p2_draft("MEETING", *args),
            "oa.seal.draft": lambda *args: self._p2_draft("SEAL", *args),
            "oa.purchase.draft": lambda *args: self._p2_draft("PURCHASE", *args),
            "oa.request.submit": self._submit,
            "oa.request.query": self._query,
            "oa.request.cancel": self._cancel,
            "oa.workflow.todo": self._todo,
            "oa.workflow.act": self._workflow_act,
            "oa.profile.get": self._profile_get,
            "oa.profile.bind": self._profile_bind,
            "oa.meta.options": self._meta_options,
            "oa.knowledge.search": self._knowledge_search,
            "oa.notice.draft": lambda *args: self._p3_draft("NOTICE", *args),
            "oa.archive.draft": lambda *args: self._p3_draft("ARCHIVE", *args),
            "oa.directory.query": self._directory_query,
            "oa.dashboard.summary": self._dashboard_summary,
        }.get(task_type)
        if handler is None:
            raise OaError("CAPABILITY_NOT_FOUND", f"未知能力：{task_type}", 404)

        task = handler(input_data or {}, actor_id, client_task_id, trace_id)
        if skill_id:
            task.skill_id = skill_id
        # 内存 store 靠对象引用；SQL store 必须显式回写最终状态。
        self.store.put(task)
        if client_task_id:
            self._client_tasks[client_task_id] = task.task_id
        return self._view(task)

    def get_task(self, task_id: str) -> dict[str, Any]:
        task = self.store.get(task_id)
        if task is None:
            raise OaError("TASK_NOT_FOUND", f"任务不存在：{task_id}", 404)
        self._check_expiry(task)
        return self._view(task)

    def events(self, task_id: str, after_seq: int = 0) -> dict[str, Any]:
        task = self.store.get(task_id)
        if task is None:
            raise OaError("TASK_NOT_FOUND", f"任务不存在：{task_id}", 404)
        items = [item for item in task.events if item["seq"] > after_seq]
        return {
            "items": items,
            "nextSeq": items[-1]["seq"] if items else after_seq,
            "terminal": task.status in {"SUCCEEDED", "FAILED", "REJECTED", "CANCELLED"},
        }

    def confirm(
        self,
        task_id: str,
        token: str,
        decision: str,
        comment: str | None,
        actor_id: str,
    ) -> dict[str, Any]:
        task = self.store.get(task_id)
        if task is None:
            raise OaError("TASK_NOT_FOUND", f"任务不存在：{task_id}", 404)
        if task.status != "WAITING_CONFIRM":
            raise OaError(
                "TASK_STATE_CONFLICT", f"任务当前状态不可确认：{task.status}", 409
            )
        if not token or token != task.confirmation_token:
            raise OaError("CONFIRM_TOKEN_INVALID", "确认令牌无效", 409)
        if decision.upper() != "APPROVE":
            task.status = "REJECTED"
            task.error = {
                "code": "CONFIRM_REJECTED",
                "category": "USER_REJECTED",
                "retryable": False,
                "message": "用户拒绝确认",
            }
            task.confirmation = _closed_confirmation(task.confirmation, "REJECTED")
            task.updated_at = datetime.now(timezone.utc)
            task.add_event("REJECTED", {"comment": comment})
            self.store.put(task)
            return self._view(task)

        try:
            output = self._execute_pending(task, actor_id, comment)
            task.status = "SUCCEEDED"
            task.output = output
            task.error = None
            task.confirmation = _closed_confirmation(task.confirmation, "APPROVED")
            task.updated_at = datetime.now(timezone.utc)
            task.add_event("SUCCEEDED", {})
        except OaError as exc:
            task.status = "FAILED"
            task.error = {
                "code": exc.code,
                "category": "VALIDATION" if exc.status_code == 422 else "INTERNAL",
                "retryable": False,
                "message": exc.message,
            }
            task.confirmation = _closed_confirmation(task.confirmation, "FAILED")
            task.updated_at = datetime.now(timezone.utc)
            task.add_event("FAILED", {"message": exc.message})
        self.store.put(task)
        return self._view(task)

    def cancel_task(
        self, task_id: str, actor_id: str, reason: str | None
    ) -> dict[str, Any]:
        task = self.store.get(task_id)
        if task is None:
            raise OaError("TASK_NOT_FOUND", f"任务不存在：{task_id}", 404)
        if task.status in {"SUCCEEDED", "FAILED", "REJECTED", "CANCELLED"}:
            raise OaError("TASK_STATE_CONFLICT", f"任务已终态：{task.status}", 409)
        draft_no = (task.output or {}).get("draftNo") if task.output else None
        if task.pending and task.pending.get("kind") == "submit":
            draft_no = task.pending.get("draftNo")
        if draft_no:
            try:
                self.request_service.cancel(draft_no, actor_id, reason)
            except OaError:
                pass
        task.status = "CANCELLED"
        if task.confirmation:
            task.confirmation = _closed_confirmation(task.confirmation, "CANCELLED")
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("CANCELLED", {"reason": reason})
        self.store.put(task)
        return self._view(task)

    # ---------- 能力实现 ----------

    def _draft(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        text = _text_input(input_data)
        if not text:
            raise OaError("VALIDATION_ERROR", "缺少 text", 400)
        context = _build_leave_context(
            self.identity, actor_id, text, input_data.get("context")
        )
        case = LeaveCase(
            id=f"canonical-{uuid.uuid4().hex[:8]}",
            input=text,
            now=context.now,
            timezone=context.timezone,
            context=context,
            expected=ExpectedLeave(fields={}, missing=[], submittable=True),
        )
        try:
            prediction = self._get_extractor().extract(case)
        except Exception as exc:  # noqa: BLE001
            raise OaError("DEPENDENCY", f"抽取服务不可用：{exc}", 503) from exc
        prediction = postprocess_prediction(prediction, case)
        draft = LeaveDraft(**prediction.fields)
        report = validate_leave(draft, context)
        questions = questions_for(report, draft) if report.blocking else []
        view = self.request_service.create_draft(draft, context, actor_id)
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = {
            "draftNo": view["draftNo"],
            "formType": "LEAVE",
            "status": view["status"],
            "submittable": report.submittable,
            "fields": view["fields"],
            "validation": view["validation"],
            "questions": [
                {
                    "field": question.field,
                    "text": question.text,
                    "options": question.options,
                }
                for question in questions
            ],
            "approvalChain": view["approvalChain"],
            "retrieval": [
                hit.to_dict() for hit in self.retrieval.search(text, "LEAVE", context)
            ],
            "applicant": self.identity.profile(actor_id),
        }
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("SUCCEEDED", {"draftNo": view["draftNo"]})
        return task

    def _matter_draft(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        text = _text_input(input_data)
        if not text:
            raise OaError("VALIDATION_ERROR", "缺少 text", 400)
        context = _build_matter_context(
            self.identity, actor_id, text, input_data.get("context")
        )
        case = MatterCase(
            id=f"canonical-matter-{uuid.uuid4().hex[:8]}",
            input=text,
            now=context.now,
            timezone=context.timezone,
            context=context,
            expected=ExpectedMatter(fields={}, missing=[], submittable=True),
        )
        try:
            prediction = self._get_matter_extractor().extract(case)
        except Exception as exc:  # noqa: BLE001
            raise OaError("DEPENDENCY", f"公文抽取服务不可用：{exc}", 503) from exc
        prediction = postprocess_matter(prediction, case)
        draft = MatterDraft(**prediction.fields)
        report = validate_matter(draft, context)
        missing = matter_blocking_fields(report, draft) if report.blocking else []
        view = self.request_service.create_draft(
            draft, context, actor_id, form_type="MATTER"
        )
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = {
            "draftNo": view["draftNo"],
            "formType": "MATTER",
            "status": view["status"],
            "submittable": report.submittable,
            "fields": draft.model_dump(mode="json"),
            "validation": view["validation"],
            "questions": [
                {"field": field, "text": f"请补充{field}"} for field in missing
            ],
            "missing": missing,
            "approvalChain": view["approvalChain"],
            "retrieval": [
                hit.to_dict() for hit in self.retrieval.search(text, "MATTER", context)
            ],
            "applicant": self.identity.profile(actor_id),
        }
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("SUCCEEDED", {"formType": "MATTER", "draftNo": view["draftNo"]})
        return task

    def _p2_draft(
        self,
        domain_key: str,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        text = _text_input(input_data)
        if not text:
            raise OaError("VALIDATION_ERROR", "缺少 text", 400)
        context = _build_p2_context(
            self.identity, domain_key, actor_id, text, input_data.get("context")
        )
        form_type = getattr(FormType, domain_key)
        case = GenericCase(
            id=f"canonical-{domain_key.lower()}-{uuid.uuid4().hex[:8]}",
            input=text,
            now=context.now,
            timezone=context.timezone,
            context=context,
            expected=ExpectedForm(
                form_type=form_type, fields={}, missing=[], submittable=True
            ),
        )
        try:
            prediction = self._get_p2_extractor(domain_key).extract(case)
        except Exception as exc:  # noqa: BLE001
            raise OaError(
                "DEPENDENCY", f"{domain_key} 抽取服务不可用：{exc}", 503
            ) from exc
        prediction = postprocess_p2(prediction, case)
        draft_model, validator = {
            "MEETING": (MeetingDraft, validate_meeting),
            "SEAL": (SealDraft, validate_seal),
            "PURCHASE": (PurchaseDraft, validate_purchase),
        }[domain_key]
        draft = draft_model(**prediction.fields)
        report = validator(draft, context)
        view = self.request_service.create_draft(
            draft, context, actor_id, form_type=domain_key
        )
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = {
            "draftNo": view["draftNo"],
            "formType": domain_key,
            "status": view["status"],
            "submittable": report.submittable,
            "fields": draft.model_dump(mode="json"),
            "validation": view["validation"],
            "questions": [
                {"field": field, "text": f"请补充{field}"}
                for field in prediction.missing_fields
            ],
            "missing": list(prediction.missing_fields),
            "approvalChain": view["approvalChain"],
            "retrieval": [
                hit.to_dict()
                for hit in self.retrieval.search(text, domain_key, context)
            ],
            "applicant": self.identity.profile(actor_id),
        }
        task.updated_at = datetime.now(timezone.utc)
        task.add_event(
            "SUCCEEDED", {"formType": domain_key, "draftNo": view["draftNo"]}
        )
        return task

    def _p3_draft(
        self,
        domain_key: str,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        context = _build_p3_context(
            self.identity, domain_key, actor_id, input_data.get("context")
        )
        draft_model, validator = {
            "NOTICE": (NoticeDraft, validate_notice),
            "ARCHIVE": (ArchiveDraft, validate_archive),
        }[domain_key]
        text = _text_input(input_data)
        if text:
            form_type = getattr(FormType, domain_key)
            case = GenericCase(
                id=f"canonical-{domain_key.lower()}-{uuid.uuid4().hex[:8]}",
                input=text,
                now=context.now,
                timezone=context.timezone,
                context=context,
                expected=ExpectedForm(
                    form_type=form_type, fields={}, missing=[], submittable=True
                ),
            )
            try:
                prediction = self._get_p3_extractor(domain_key).extract(case)
            except Exception as exc:  # noqa: BLE001
                raise OaError(
                    "DEPENDENCY", f"{domain_key} 抽取服务不可用：{exc}", 503
                ) from exc
            prediction = postprocess_p3(prediction, case)
            draft = draft_model.model_validate(prediction.fields)
            missing = prediction.missing_fields
        else:
            fields = input_data.get("fields") or input_data.get("draft")
            if not isinstance(fields, dict) or not fields:
                raise OaError(
                    "VALIDATION_ERROR",
                    f"{domain_key} 需要 text 或结构化 fields 输入",
                    400,
                )
            draft = draft_model.model_validate(fields)
            missing = []
        report = validator(draft, context)
        view = self.request_service.create_draft(
            draft, context, actor_id, form_type=domain_key
        )
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = {
            "draftNo": view["draftNo"],
            "formType": domain_key,
            "status": view["status"],
            "submittable": report.submittable,
            "fields": draft.model_dump(mode="json"),
            "validation": view["validation"],
            "missing": list(missing),
            "approvalChain": view["approvalChain"],
            "retrieval": [
                hit.to_dict()
                for hit in self.retrieval.search(text or "", domain_key, context)
            ],
            "applicant": self.identity.profile(actor_id),
        }
        task.updated_at = datetime.now(timezone.utc)
        task.add_event(
            "SUCCEEDED", {"formType": domain_key, "draftNo": view["draftNo"]}
        )
        return task

    def _directory_query(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        text = (
            input_data.get("text")
            or input_data.get("query")
            or input_data.get("keyword")
        )
        items = DirectoryService().query(text)
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = {"items": items, "total": len(items)}
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("SUCCEEDED", {"total": len(items)})
        return task

    def _dashboard_summary(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        summary = DashboardService(
            session_factory=self.request_service.session_factory
        ).summary()
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = summary
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("SUCCEEDED", {})
        return task

    def _submit(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        draft_no = input_data.get("draftNo") or input_data.get("draft_no")
        if not draft_no:
            # 对话里“提交这个草稿”通常不会带编号：取该 Actor 最新可提交草稿。
            for item in self.request_service.list_my_requests(actor_id):
                if item["status"] in {"DRAFT", "RETURNED"}:
                    draft_no = item["draftNo"]
                    break
        if not draft_no:
            raise OaError("VALIDATION_ERROR", "缺少 draftNo，且没有可提交草稿", 400)
        draft = self.request_service.get(str(draft_no))
        task = self._task(actor_id)
        task.status = "WAITING_CONFIRM"
        task.output = {
            "draftNo": draft["draftNo"],
            "formType": draft.get("formType"),
            "fields": draft["fields"],
        }
        token = secrets.token_urlsafe(24)
        task.confirmation_token = token
        task.expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=_CONFIRM_TTL_SECONDS
        )
        form_labels = {
            "LEAVE": "请假单",
            "MATTER": "公文",
            "MEETING": "会议室预约",
            "SEAL": "用印申请",
            "PURCHASE": "采购/维修立项",
            "NOTICE": "公告/通知",
            "ARCHIVE": "归档元数据",
        }
        form_type = draft.get("formType") or "LEAVE"
        task.confirmation = {
            "token": token,
            "title": f"确认提交{form_labels.get(form_type, '单据')}",
            "riskLevel": "MEDIUM",
            "status": "PENDING",
            "fields": _confirmation_fields(draft["fields"]),
            "expiresAt": _iso(task.expires_at),
        }
        task.pending = {
            "kind": "submit",
            "draftNo": draft["draftNo"],
            "clientTaskId": client_task_id or f"canonical-{task.task_id}",
        }
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("WAITING_CONFIRM", {"draftNo": draft["draftNo"]})
        return task

    def _query(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        request_no = input_data.get("requestNo") or input_data.get("request_no")
        if not request_no:
            raise OaError("VALIDATION_ERROR", "缺少 requestNo", 400)
        view = self.request_service.get(str(request_no))
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = view
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("SUCCEEDED", {"requestNo": view.get("requestNo")})
        return task

    def _cancel(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        key = (
            input_data.get("requestNo")
            or input_data.get("request_no")
            or input_data.get("draftNo")
            or input_data.get("draft_no")
        )
        if not key:
            raise OaError("VALIDATION_ERROR", "缺少 requestNo 或 draftNo", 400)
        view = self.request_service.get(str(key))
        task = self._task(actor_id)
        task.status = "WAITING_CONFIRM"
        task.output = {
            "draftNo": view["draftNo"],
            "requestNo": view["requestNo"],
            "formType": view.get("formType"),
            "fields": view.get("fields") or {},
        }
        token = secrets.token_urlsafe(24)
        task.confirmation_token = token
        task.expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=_CONFIRM_TTL_SECONDS
        )
        task.confirmation = {
            "token": token,
            "title": "确认取消单据",
            "riskLevel": "MEDIUM",
            "status": "PENDING",
            "fields": [
                {"label": "单据号", "value": view.get("requestNo") or view["draftNo"]},
                {"label": "当前状态", "value": view["status"]},
            ],
            "expiresAt": _iso(task.expires_at),
        }
        task.pending = {"kind": "cancel", "key": str(key)}
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("WAITING_CONFIRM", {"key": str(key)})
        return task

    def _todo(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        items = self.request_service.list_todos(actor_id)
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = {"items": items, "total": len(items)}
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("SUCCEEDED", {"total": len(items)})
        return task

    def _workflow_act(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        request_no = input_data.get("requestNo") or input_data.get("request_no")
        action = str(input_data.get("action") or "").upper()
        if not request_no or action not in {"APPROVE", "REJECT", "RETURN"}:
            raise OaError(
                "VALIDATION_ERROR",
                "需要 requestNo 和 action(APPROVE/REJECT/RETURN)",
                400,
            )
        view = self.request_service.get(str(request_no))
        task = self._task(actor_id)
        task.status = "WAITING_CONFIRM"
        task.output = {"requestNo": view["requestNo"], "action": action}
        token = secrets.token_urlsafe(24)
        task.confirmation_token = token
        task.expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=_CONFIRM_TTL_SECONDS
        )
        task.confirmation = {
            "token": token,
            "title": f"确认审批动作：{action}",
            "riskLevel": "HIGH",
            "status": "PENDING",
            "fields": [
                {"label": "单据号", "value": view.get("requestNo")},
                {"label": "动作", "value": action},
                {"label": "意见", "value": str(input_data.get("comment") or "")},
            ],
            "expiresAt": _iso(task.expires_at),
        }
        task.pending = {
            "kind": "workflow_act",
            "requestNo": str(request_no),
            "action": action,
            "comment": input_data.get("comment"),
        }
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("WAITING_CONFIRM", {"action": action})
        return task

    def _profile_get(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = self.identity.profile(actor_id)
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("SUCCEEDED", {})
        return task

    def _profile_bind(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        profile = self.identity.bind(actor_id, input_data)
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = profile
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("SUCCEEDED", {"bound": True})
        return task

    def _knowledge_search(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        query = _text_input(input_data)
        if not query:
            raise OaError("VALIDATION_ERROR", "缺少 query", 400)
        form_type = input_data.get("formType")
        hits = self.retrieval.search(query, form_type, input_data.get("context"))
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = {"items": [hit.to_dict() for hit in hits], "total": len(hits)}
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("SUCCEEDED", {"total": len(hits)})
        return task

    def _meta_options(
        self,
        input_data: dict[str, Any],
        actor_id: str,
        client_task_id: str | None,
        trace_id: str | None,
    ) -> CanonicalTask:
        task = self._task(actor_id)
        task.status = "SUCCEEDED"
        task.output = {
            "leaveTypes": [item.value for item in LeaveType],
            "docTypes": [item.value for item in DocType],
            "securityLevels": [item.value for item in SecurityLevel],
        }
        task.updated_at = datetime.now(timezone.utc)
        task.add_event("SUCCEEDED", {})
        return task

    # ---------- 内部 ----------

    def _task(self, actor_id: str) -> CanonicalTask:
        task = CanonicalTask(task_id=f"oa_{uuid.uuid4().hex[:16]}", actor_id=actor_id)
        raw = task.task_id + str(task.created_at.timestamp())
        task.confirmation_token = None
        self.store.put(task)
        return task

    def _get_extractor(self) -> Any:
        if self._extractor is None:
            self._extractor = self.extractor_factory()
        return self._extractor

    def _get_matter_extractor(self) -> Any:
        if self._matter_extractor is None:
            self._matter_extractor = self.matter_extractor_factory()
        return self._matter_extractor

    def _get_p2_extractor(self, domain_key: str) -> Any:
        if domain_key not in self._p2_extractors:
            self._p2_extractors[domain_key] = self.p2_extractor_factory(domain_key)
        return self._p2_extractors[domain_key]

    def _get_p3_extractor(self, domain_key: str) -> Any:
        if domain_key not in self._p3_extractors:
            self._p3_extractors[domain_key] = self.p3_extractor_factory(domain_key)
        return self._p3_extractors[domain_key]

    def _execute_pending(
        self, task: CanonicalTask, actor_id: str, comment: str | None
    ) -> dict[str, Any]:
        pending = task.pending or {}
        kind = pending.get("kind")
        if kind == "submit":
            return self.request_service.submit(
                pending["draftNo"], pending["clientTaskId"], confirmed=True
            )
        if kind == "cancel":
            return self.request_service.cancel(pending["key"], actor_id, comment)
        if kind == "workflow_act":
            action = pending["action"]
            if action == "APPROVE":
                return self.request_service.approve(
                    pending["requestNo"], actor_id, pending.get("comment")
                )
            if action == "REJECT":
                return self.request_service.reject(
                    pending["requestNo"], actor_id, pending.get("comment")
                )
            return self.request_service.return_for_revision(
                pending["requestNo"], actor_id, pending.get("comment")
            )
        raise OaError("TASK_STATE_CONFLICT", "待确认动作无效", 409)

    def _check_expiry(self, task: CanonicalTask) -> None:
        expires_at = task.expires_at
        if expires_at is not None and expires_at.tzinfo is None:
            # MySQL DateTime 读出为 naive；统一按 UTC 处理，避免 aware/naive 比较抛 500。
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if (
            task.status == "WAITING_CONFIRM"
            and expires_at is not None
            and datetime.now(timezone.utc) > expires_at
        ):
            task.status = "FAILED"
            task.error = {
                "code": "CONFIRM_EXPIRED",
                "category": "TIMEOUT",
                "retryable": False,
                "message": "确认令牌已过期",
            }
            task.confirmation = _closed_confirmation(task.confirmation, "EXPIRED")
            task.updated_at = datetime.now(timezone.utc)
            task.add_event("FAILED", {"message": "确认令牌已过期"})
            self.store.put(task)

    def _view(self, task: CanonicalTask) -> dict[str, Any]:
        output = task.output
        if isinstance(output, dict) and (
            output.get("draftNo") or output.get("requestNo")
        ):
            kind = "requests" if output.get("requestNo") else "drafts"
            output = _decorate_output(dict(output), output, kind)
        return {
            "taskId": task.task_id,
            "status": task.status,
            "skillId": task.skill_id,
            "output": output,
            "error": task.error,
            "confirmation": task.confirmation,
            "confirmationExpiresAt": _iso(task.expires_at) if task.expires_at else None,
            "progress": 100 if task.status == "SUCCEEDED" else 0,
            "currentStep": task.status,
            "cancelSupported": True,
            "events": task.events,
        }


def _decorate_view(view: dict[str, Any], kind: str = "requests") -> dict[str, Any]:
    """给底座 UI 增加可读标题/摘要/预览地址。"""

    key = view.get("requestNo") or view.get("draftNo") or ""
    form_type = view.get("formType") or "LEAVE"
    decorated = dict(view)
    decorated["title"] = FORM_TITLES.get(form_type, "单据审批单")
    decorated["summary"] = summary_for(view)
    decorated["previewUrl"] = preview_url(key, kind) if key else ""
    return decorated


def _decorate_output(
    output: dict[str, Any], view: dict[str, Any], kind: str = "drafts"
) -> dict[str, Any]:
    key = view.get("requestNo") or view.get("draftNo") or ""
    form_type = view.get("formType") or "LEAVE"
    output["title"] = FORM_TITLES.get(form_type, "单据审批单")
    output["summary"] = summary_for(view)
    output["previewUrl"] = preview_url(key, kind) if key else ""
    return output


def _text_input(input_data: dict[str, Any]) -> str | None:
    for key in ("text", "message", "content", "query"):
        value = input_data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _build_leave_context(
    identity: IdentityService, actor_id: str, text: str, context_payload: Any
) -> LeaveContext:
    if isinstance(context_payload, dict):
        return LeaveContext.model_validate(context_payload)
    binding = identity.employee_binding(actor_id)
    return LeaveContext(
        now=datetime.now(timezone.utc),
        timezone="Asia/Shanghai",
        binding=binding,
        leave_balance={
            LeaveType.ANNUAL: 20,
            LeaveType.SICK: 10,
            LeaveType.PERSONAL: 10,
            LeaveType.COMPENSATORY: 10,
            LeaveType.MARRIAGE: 3,
            LeaveType.PATERNITY: 15,
            LeaveType.BEREAVEMENT: 3,
        },
        project_staff_count=3,
        project_min_staffing=2,
        directory={"李四": "10020", "王五": "10021"},
        source_text=text,
    )


def _build_matter_context(
    identity: IdentityService, actor_id: str, text: str, context_payload: Any
) -> MatterContext:
    if isinstance(context_payload, dict):
        return MatterContext.model_validate(context_payload)
    binding = identity.employee_binding(actor_id)
    return MatterContext(
        now=datetime.now(timezone.utc),
        timezone="Asia/Shanghai",
        binding=binding,
        directory={
            "信息中心": "30001",
            "业委会": "30002",
            "供应商甲公司": "30003",
            "项目三部": "30004",
            "公司领导": "30005",
            "财务部": "30006",
        },
        numbering=MatterNumbering(dept_code="物"),
        source_text=text,
    )


def _build_p2_context(
    identity: IdentityService,
    domain_key: str,
    actor_id: str,
    text: str,
    context_payload: Any,
) -> Any:
    if isinstance(context_payload, dict):
        model = {
            "MEETING": MeetingContext,
            "SEAL": SealContext,
            "PURCHASE": PurchaseContext,
        }[domain_key]
        return model.model_validate(context_payload)
    binding = identity.employee_binding(actor_id)
    now = datetime.now(timezone.utc)
    if domain_key == "MEETING":
        return MeetingContext(
            now=now,
            binding=binding,
            rooms=[
                MeetingRoom(
                    name="3号楼会议室",
                    capacity=8,
                    equipment=["投影", "白板"],
                    project_id="P-3",
                ),
                MeetingRoom(
                    name="区域会议室",
                    capacity=20,
                    equipment=["视频", "投影"],
                    project_id=None,
                ),
            ],
            source_text=text,
        )
    if domain_key == "SEAL":
        return SealContext(
            now=now,
            binding=binding,
            allowed_seal_types=[SealType.OFFICIAL, SealType.CONTRACT],
            max_copies=5,
            source_text=text,
        )
    return PurchaseContext(
        now=now,
        binding=binding,
        budget_limits={
            "MAINT": Decimal("10000"),
            "IT": Decimal("5000"),
        },
        approved_suppliers=["甲公司", "乙公司"],
        quote_threshold=Decimal("5000"),
        source_text=text,
    )


def _build_p3_context(
    identity: IdentityService,
    domain_key: str,
    actor_id: str,
    context_payload: Any,
) -> Any:
    if isinstance(context_payload, dict):
        model = {"NOTICE": NoticeContext, "ARCHIVE": ArchiveContext}[domain_key]
        return model.model_validate(context_payload)
    binding = identity.employee_binding(actor_id)
    now = datetime.now(timezone.utc)
    if domain_key == "NOTICE":
        return NoticeContext(now=now, binding=binding)
    return ArchiveContext(now=now, binding=binding)


def _confirmation_fields(fields: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {"label": key, "value": str(value)}
        for key, value in fields.items()
        if value not in (None, "", [])
    ][:12]


def _closed_confirmation(
    confirmation: dict[str, Any] | None, status: str
) -> dict[str, Any] | None:
    if confirmation is None:
        return None
    return {**confirmation, "status": status}


_CAPABILITIES = [
    {
        "capabilityId": "oa.request.draft",
        "taskType": "oa.request.draft",
        "name": "生成单据草稿",
        "description": "从自然语言抽取请假单草稿，返回字段、规则结果、追问",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.matter.draft",
        "taskType": "oa.matter.draft",
        "name": "生成公文草稿",
        "description": "从自然语言抽取公文要素，返回字段、规则结果、追问",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.meeting.draft",
        "taskType": "oa.meeting.draft",
        "name": "会议室预约草稿",
        "description": "从自然语言抽取会议室、时间、人数、设备，返回规则结果",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.seal.draft",
        "taskType": "oa.seal.draft",
        "name": "用印申请草稿",
        "description": "抽取印章类型、文件、份数、外带与风险规则",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.purchase.draft",
        "taskType": "oa.purchase.draft",
        "name": "采购/维修立项草稿",
        "description": "抽取采购/维修要素、金额、供应商、预算与比价规则",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.request.submit",
        "taskType": "oa.request.submit",
        "name": "提交单据",
        "description": "用户确认后提交草稿，进入串行审批",
        "readOnly": False,
        "requiresConfirmation": True,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.request.query",
        "taskType": "oa.request.query",
        "name": "查询单据",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.request.cancel",
        "taskType": "oa.request.cancel",
        "name": "取消单据",
        "readOnly": False,
        "requiresConfirmation": True,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.workflow.todo",
        "taskType": "oa.workflow.todo",
        "name": "待办与已办",
        "description": "待我审批/我发起/已办",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.workflow.act",
        "taskType": "oa.workflow.act",
        "name": "审批动作",
        "description": "通过/驳回/退回",
        "readOnly": False,
        "requiresConfirmation": True,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.profile.get",
        "taskType": "oa.profile.get",
        "name": "读取办公身份",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.profile.bind",
        "taskType": "oa.profile.bind",
        "name": "绑定办公身份",
        "readOnly": False,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.meta.options",
        "taskType": "oa.meta.options",
        "name": "枚举元数据",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.knowledge.search",
        "taskType": "oa.knowledge.search",
        "name": "制度与历史检索",
        "description": "三路检索制度/上下文/历史单据，只服务草稿与规则解释",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.notice.draft",
        "taskType": "oa.notice.draft",
        "name": "公告/通知草稿",
        "description": "结构化公告要素：范围、有效期、渠道、审批",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.archive.draft",
        "taskType": "oa.archive.draft",
        "name": "文档归档元数据草稿",
        "description": "结构化归档元数据：文种、年度、密级、保管期限",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.directory.query",
        "taskType": "oa.directory.query",
        "name": "组织通讯录",
        "description": "按项目/部门/岗位/姓名查询审批人",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
    {
        "capabilityId": "oa.dashboard.summary",
        "taskType": "oa.dashboard.summary",
        "name": "基础看板",
        "description": "单据量、审批、知识卡、Outbox 只读聚合",
        "readOnly": True,
        "requiresConfirmation": False,
        "executionModes": ["SYNC"],
    },
]

_SKILLS = [
    {
        "skillId": "oa.leave",
        "name": "请假申请",
        "description": "请假草稿、提交、查询与取消",
        "capabilities": [
            "oa.request.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "capabilityIds": [
            "oa.request.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "partial": False,
        "requiresConfirmation": True,
        "mode": "MIXED",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.matter",
        "name": "公文/事项",
        "description": "公文要素草稿、提交、查询与取消",
        "capabilities": [
            "oa.matter.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "capabilityIds": [
            "oa.matter.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "partial": False,
        "requiresConfirmation": True,
        "mode": "MIXED",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.meeting",
        "name": "会议室预约",
        "description": "会议室草稿、提交、查询与取消",
        "capabilities": [
            "oa.meeting.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "capabilityIds": [
            "oa.meeting.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "partial": False,
        "requiresConfirmation": True,
        "mode": "MIXED",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.seal",
        "name": "用印申请",
        "description": "用印草稿、提交、查询与取消",
        "capabilities": [
            "oa.seal.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "capabilityIds": [
            "oa.seal.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "partial": False,
        "requiresConfirmation": True,
        "mode": "MIXED",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.purchase",
        "name": "采购/维修立项",
        "description": "采购/维修草稿、提交、查询与取消",
        "capabilities": [
            "oa.purchase.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "capabilityIds": [
            "oa.purchase.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "partial": False,
        "requiresConfirmation": True,
        "mode": "MIXED",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.notice",
        "name": "公告/通知",
        "description": "公告草稿、提交、查询与取消",
        "capabilities": [
            "oa.notice.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "capabilityIds": [
            "oa.notice.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "partial": False,
        "requiresConfirmation": True,
        "mode": "MIXED",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.archive",
        "name": "文档归档",
        "description": "归档草稿、提交、查询与取消",
        "capabilities": [
            "oa.archive.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "capabilityIds": [
            "oa.archive.draft", "oa.request.submit", "oa.request.query",
            "oa.request.cancel",
        ],
        "partial": False,
        "requiresConfirmation": True,
        "mode": "MIXED",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.workflow",
        "name": "审批待办",
        "description": "待办/已办、审批动作与单据查询",
        "capabilities": ["oa.workflow.todo", "oa.workflow.act", "oa.request.query"],
        "capabilityIds": ["oa.workflow.todo", "oa.workflow.act", "oa.request.query"],
        "partial": False,
        "requiresConfirmation": True,
        "mode": "MIXED",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.profile",
        "name": "办公身份",
        "description": "办公身份读取/绑定与枚举元数据",
        "capabilities": ["oa.profile.get", "oa.profile.bind", "oa.meta.options"],
        "capabilityIds": ["oa.profile.get", "oa.profile.bind", "oa.meta.options"],
        "partial": False,
        "requiresConfirmation": False,
        "mode": "MIXED",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.knowledge",
        "name": "制度与历史检索",
        "description": "制度/历史单据检索，只服务草稿与规则解释",
        "capabilities": ["oa.knowledge.search"],
        "capabilityIds": ["oa.knowledge.search"],
        "partial": False,
        "requiresConfirmation": False,
        "mode": "READ_ONLY",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.directory",
        "name": "组织通讯录",
        "description": "按项目/部门/岗位/姓名查询审批人",
        "capabilities": ["oa.directory.query"],
        "capabilityIds": ["oa.directory.query"],
        "partial": False,
        "requiresConfirmation": False,
        "mode": "READ_ONLY",
        "executionModes": ["SYNC"],
    },
    {
        "skillId": "oa.dashboard",
        "name": "基础看板",
        "description": "单据量、审批、知识卡与 Outbox 只读聚合",
        "capabilities": ["oa.dashboard.summary"],
        "capabilityIds": ["oa.dashboard.summary"],
        "partial": False,
        "requiresConfirmation": False,
        "mode": "READ_ONLY",
        "executionModes": ["SYNC"],
    },
]

_SKILL_MAP = {skill["skillId"]: skill for skill in _SKILLS}

_PERMISSIONS = {
    "agentUse": "agent:oa-entry-agent:use",
    "agentUseRoles": ["BASE", "WORKER", "ADMIN"],
    "capabilities": {
        "oa.request.draft": ["BASE", "WORKER", "ADMIN"],
        "oa.matter.draft": ["BASE", "WORKER", "ADMIN"],
        "oa.meeting.draft": ["BASE", "WORKER", "ADMIN"],
        "oa.seal.draft": ["BASE", "WORKER", "ADMIN"],
        "oa.purchase.draft": ["BASE", "WORKER", "ADMIN"],
        "oa.request.submit": ["BASE", "WORKER", "ADMIN"],
        "oa.request.query": ["BASE", "WORKER", "ADMIN"],
        "oa.request.cancel": ["BASE", "WORKER", "ADMIN"],
        "oa.workflow.todo": ["BASE", "WORKER", "ADMIN"],
        "oa.workflow.act": ["WORKER", "ADMIN"],
        "oa.profile.get": ["BASE", "WORKER", "ADMIN"],
        "oa.profile.bind": ["BASE", "WORKER", "ADMIN"],
        "oa.meta.options": ["BASE", "WORKER", "ADMIN"],
        "oa.knowledge.search": ["BASE", "WORKER", "ADMIN"],
        "oa.notice.draft": ["BASE", "WORKER", "ADMIN"],
        "oa.archive.draft": ["BASE", "WORKER", "ADMIN"],
        "oa.directory.query": ["BASE", "WORKER", "ADMIN"],
        "oa.dashboard.summary": ["WORKER", "ADMIN"],
    },
}
