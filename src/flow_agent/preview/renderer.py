"""A4 单据预览 HTML。

只依赖标准库；演示数据全部自造，不接真实公司/个人。
"""

from __future__ import annotations

import html
import json
from typing import Any

from flow_agent.config import get_settings

FORM_TITLES = {
    "LEAVE": "请假申请单",
    "MATTER": "公文/事项审批单",
    "MEETING": "会议室预约单",
    "SEAL": "用印审批单",
    "PURCHASE": "采购/维修立项申请单",
    "NOTICE": "公告/通知发布单",
    "ARCHIVE": "文档归档登记单",
}

FIELD_LABELS = {
    "leave_type": "请假类型",
    "start_date": "开始日期",
    "end_date": "结束日期",
    "start_period": "开始时段",
    "end_period": "结束时段",
    "duration_days": "请假天数",
    "reason": "请假原因",
    "handover_actor_id": "交接人",
    "attachment_ids": "附件",
    "retroactive": "是否补请",
    "doc_type": "文种",
    "title": "标题",
    "addressee": "主送",
    "cc": "抄送",
    "security_level": "密级",
    "urgency": "紧急程度",
    "project_id": "项目",
    "doc_number": "文号",
    "room_name": "会议室",
    "meeting_date": "会议日期",
    "start_time": "开始时间",
    "end_time": "结束时间",
    "attendees": "参会人数",
    "equipment": "设备",
    "purpose": "用途",
    "seal_type": "印章类型",
    "document_name": "文件名称",
    "copies": "份数",
    "outbound": "是否外带",
    "destination": "外带去向",
    "contract_no": "合同编号",
    "purchase_type": "类型",
    "item": "事项",
    "amount": "金额",
    "supplier": "供应商",
    "budget_code": "预算科目",
    "emergency": "是否紧急",
    "quote_count": "比价家数",
    "scope": "范围",
    "building": "楼栋",
    "valid_from": "生效日期",
    "valid_to": "失效日期",
    "channels": "发布渠道",
    "content_summary": "公告摘要",
    "file_name": "文件名",
    "year": "年度",
    "retention_years": "保管年限",
    "keywords": "关键词",
}

VALUE_LABELS = {
    "LEAVE": {
        "ANNUAL": "年假",
        "SICK": "病假",
        "PERSONAL": "事假",
        "COMPENSATORY": "调休",
        "MARRIAGE": "婚假",
        "MATERNITY": "产假",
        "PATERNITY": "陪产假",
        "BEREAVEMENT": "丧假",
    },
    "PERIOD": {"AM": "上午", "PM": "下午", "FULL": "全天"},
    "STATUS": {
        "DRAFT": "草稿",
        "PENDING_APPROVAL": "待审批",
        "APPROVED": "已通过",
        "REJECTED": "已驳回",
        "RETURNED": "已退回",
        "CANCELLED": "已取消",
        "CLOSED": "已关闭",
        "PENDING": "待处理",
    },
    "DOC": {
        "NOTICE": "通知",
        "REQUEST": "请示",
        "REPORT": "报告",
        "LETTER": "函",
        "MINUTES": "纪要",
        "OPINION": "意见",
    },
    "SECURITY": {"PUBLIC": "公开", "INTERNAL": "内部", "SECRET": "秘密"},
    "URGENCY": {"NORMAL": "普通", "URGENT": "紧急", "EMERGENCY": "特急"},
    "SEAL": {
        "OFFICIAL": "公章",
        "CONTRACT": "合同章",
        "FINANCE": "财务章",
        "LEGAL": "法人/法务章",
    },
    "PURCHASE": {"PURCHASE": "采购", "REPAIR": "维修"},
    "SCOPE": {"PROJECT": "项目", "BUILDING": "楼栋", "ALL": "全体"},
    "ARCHIVE_DOC": {
        "CONTRACT": "合同",
        "REPORT": "报告",
        "NOTICE": "通知",
        "MINUTES": "纪要",
        "OTHER": "其他",
    },
}


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _label(field: str) -> str:
    return FIELD_LABELS.get(field, field)


def _value(field: str, value: Any, form_type: str) -> str:
    if value is None or value == [] or value == "":
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "、".join(_value(field, item, form_type) for item in value)
    text = str(value)
    if field == "leave_type":
        return VALUE_LABELS["LEAVE"].get(text, text)
    if field in {"start_period", "end_period"}:
        return VALUE_LABELS["PERIOD"].get(text, text)
    if field == "doc_type":
        if form_type == "ARCHIVE":
            return VALUE_LABELS["ARCHIVE_DOC"].get(text, text)
        return VALUE_LABELS["DOC"].get(text, text)
    if field == "security_level":
        return VALUE_LABELS["SECURITY"].get(text, text)
    if field == "urgency":
        return VALUE_LABELS["URGENCY"].get(text, text)
    if field == "seal_type":
        return VALUE_LABELS["SEAL"].get(text, text)
    if field == "purchase_type":
        return VALUE_LABELS["PURCHASE"].get(text, text)
    if field == "scope":
        return VALUE_LABELS["SCOPE"].get(text, text)
    return text


def preview_url(key: str, kind: str = "drafts") -> str:
    return f"{get_settings().preview_base_url}/preview/{kind}/{key}"


def summary_for(view: dict[str, Any]) -> str:
    form = view.get("formType") or "LEAVE"
    fields = view.get("fields") or {}
    if form == "LEAVE":
        return (
            f"{VALUE_LABELS['LEAVE'].get(fields.get('leave_type'), fields.get('leave_type') or '')}"
            f" {fields.get('start_date') or ''} 至 {fields.get('end_date') or ''}，"
            f"{fields.get('duration_days') or ''} 天"
        )
    if form == "MATTER":
        return f"{VALUE_LABELS['DOC'].get(fields.get('doc_type'), fields.get('doc_type') or '')}：{fields.get('title') or ''}"
    if form == "MEETING":
        return (
            f"{fields.get('room_name') or ''} {fields.get('meeting_date') or ''} "
            f"{fields.get('start_time') or ''}-{fields.get('end_time') or ''}，"
            f"{fields.get('attendees') or ''} 人"
        )
    if form == "SEAL":
        return f"{VALUE_LABELS['SEAL'].get(fields.get('seal_type'), '')} {fields.get('document_name') or ''} {fields.get('copies') or ''} 份"
    if form == "PURCHASE":
        return f"{fields.get('item') or ''}，{fields.get('amount') or ''} 元，{fields.get('supplier') or ''}"
    if form == "NOTICE":
        return f"{fields.get('title') or ''}（{VALUE_LABELS['SCOPE'].get(fields.get('scope'), '')}）"
    if form == "ARCHIVE":
        return f"{fields.get('file_name') or ''}，{fields.get('year') or ''} 年"
    return ""


def _base_css() -> str:
    return """
    @page { size: A4; margin: 16mm; }
    * { box-sizing: border-box; }
    body { margin: 0; background: #e9edf2; color: #1f2937;
      font-family: "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif; }
    .toolbar { position: sticky; top: 0; z-index: 5; display: flex; gap: 12px;
      align-items: center; padding: 10px 18px; background: #0f172a; color: #e2e8f0; }
    .toolbar a, .toolbar button { color: #e2e8f0; background: #1e293b; border: 1px solid #334155;
      padding: 6px 12px; border-radius: 6px; text-decoration: none; cursor: pointer; font-size: 13px; }
    .page { width: 210mm; min-height: 297mm; margin: 18px auto; background: #fff;
      padding: 20mm 18mm; box-shadow: 0 8px 28px rgba(15,23,42,.18); }
    .org { text-align: center; font-size: 14px; letter-spacing: 4px; color: #64748b; }
    h1 { text-align: center; font-size: 26px; letter-spacing: 6px; margin: 14px 0 4px; }
    .subtitle { text-align: center; color: #64748b; font-size: 12px; margin-bottom: 18px; }
    .meta { display: flex; justify-content: space-between; font-size: 12px; color: #475569;
      border-bottom: 2px solid #0f172a; padding-bottom: 8px; }
    .badge { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px;
      background: #fef3c7; color: #92400e; }
    .badge.ok { background: #dcfce7; color: #166534; }
    .badge.bad { background: #fee2e2; color: #991b1b; }
    h2 { font-size: 14px; margin: 22px 0 8px; padding-left: 8px; border-left: 4px solid #0f172a; }
    table { width: 100%; border-collapse: collapse; font-size: 12px; }
    th, td { border: 1px solid #cbd5e1; padding: 7px 9px; text-align: left; vertical-align: top; }
    th { background: #f1f5f9; font-weight: 600; color: #334155; }
    .kv th { width: 22%; }
    .sign { display: flex; justify-content: space-between; margin-top: 46px; font-size: 13px; }
    .sign div { width: 30%; border-top: 1px solid #94a3b8; padding-top: 8px; text-align: center; color: #475569; }
    .footer { margin-top: 28px; font-size: 10px; color: #94a3b8; text-align: center; }
    .status-line { margin-top: 10px; font-size: 12px; }
    @media print { .toolbar { display: none; } body { background: #fff; } .page { margin: 0; box-shadow: none; } }
    """


def _toolbar(title: str) -> str:
    return f"""
    <div class="toolbar">
      <span>{_esc(title)}</span>
      <button onclick="window.print()">打印 / 另存 PDF</button>
      <a href="/preview">返回预览目录</a>
      <a href="http://127.0.0.1:8600/" target="_blank">回到工单系统</a>
    </div>
    """


def _status_badge(view: dict[str, Any]) -> str:
    status = view.get("status") or "DRAFT"
    label = VALUE_LABELS["STATUS"].get(status, status)
    css = (
        "ok"
        if status == "APPROVED"
        else "bad" if status in {"REJECTED", "CANCELLED"} else ""
    )
    return f'<span class="badge {css}">{_esc(label)}</span>'


def _meta(view: dict[str, Any]) -> str:
    fields = view.get("fields") or {}
    return f"""
    <div class="meta">
      <span>单据编号：{_esc(view.get('requestNo') or view.get('draftNo') or '—')}</span>
      <span>申请人：{_esc(fields.get('employee_no') or fields.get('applicant_actor_id') or '—')}</span>
      <span>部门/项目：{_esc(fields.get('dept_id') or '—')} / {_esc(fields.get('project_id') or '—')}</span>
      <span>状态：{_status_badge(view)}</span>
    </div>
    """


def _fields_table(view: dict[str, Any]) -> str:
    form_type = view.get("formType") or "LEAVE"
    fields = view.get("fields") or {}
    hidden = {
        "applicant_actor_id",
        "employee_no",
        "dept_id",
        "project_id",
        "source_text",
        "computed_duration",
        "approval_chain",
    }
    rows = []
    for key, value in fields.items():
        if key in hidden:
            continue
        rows.append(
            f"<tr><th>{_esc(_label(key))}</th><td>{_esc(_value(key, value, form_type))}</td></tr>"
        )
    return f'<table class="kv">{"".join(rows) or "<tr><td>暂无字段</td></tr>"}</table>'


def _validation_table(view: dict[str, Any]) -> str:
    rows = []
    for item in view.get("validation") or []:
        if item.get("ok"):
            continue
        rows.append(
            "<tr>"
            f"<td>{_esc(item.get('ruleCode'))}</td>"
            f"<td>{_esc(item.get('severity'))}</td>"
            f"<td>{_esc(item.get('field') or '—')}</td>"
            f"<td>{_esc(item.get('message'))}</td>"
            "</tr>"
        )
    if not rows:
        return '<p class="status-line"><span class="badge ok">规则校验通过</span></p>'
    return (
        "<table><thead><tr><th>规则</th><th>级别</th><th>字段</th><th>说明</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _workflow_table(view: dict[str, Any]) -> str:
    rows = []
    for item in view.get("workflow") or []:
        rows.append(
            "<tr>"
            f"<td>{_esc(item.get('seq'))}</td>"
            f"<td>{_esc(item.get('role'))}</td>"
            f"<td>{_esc(item.get('actorId'))}</td>"
            f"<td>{_esc(VALUE_LABELS['STATUS'].get(item.get('status'), item.get('status')))}</td>"
            f"<td>{_esc(item.get('actedAt') or '—')}</td>"
            "</tr>"
        )
    if not rows:
        return "<p>尚未进入审批。</p>"
    return (
        "<table><thead><tr><th>节点</th><th>角色</th><th>审批人</th><th>状态</th><th>时间</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _attachments_table(view: dict[str, Any]) -> str:
    items = view.get("attachments") or []
    if not items:
        return '<p style="color:#9ca3af;font-size:12px">无附件</p>'
    actor = view.get("applicantActorId") or ""
    suffix = f"?actorId={_esc(actor)}" if actor else ""
    rows = "".join(
        f"<tr><td>{_esc(item.get('fileName'))}</td>"
        f"<td>{int(item.get('sizeBytes') or 0) / 1024:.1f} KB</td>"
        f"<td>{_esc(str(item.get('sha256') or '')[:16])}…</td>"
        f"<td><a href=\"{_esc(item.get('downloadUrl'))}{suffix}\">下载</a></td></tr>"
        for item in items
    )
    return (
        "<table><thead><tr><th>文件名</th><th>大小</th><th>SHA256</th><th>操作</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def render_request(view: dict[str, Any]) -> str:
    form_type = view.get("formType") or "LEAVE"
    title = FORM_TITLES.get(form_type, "单据审批单")
    number = view.get("requestNo") or view.get("draftNo") or ""
    key = view.get("requestNo") or view.get("draftNo") or ""
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)} {_esc(number)}</title>
<style>{_base_css()}</style></head>
<body>
{_toolbar(f'{title} · 预览')}
<div class="page">
  <div class="org">示例物业服务中心 · 协同办公</div>
  <h1>{_esc(title)}</h1>
  <div class="subtitle">标准单据预览 · 演示数据</div>
  {_meta(view)}
  <h2>单据要素</h2>
  {_fields_table(view)}
  <h2>附件</h2>
  {_attachments_table(view)}
  <h2>规则校验</h2>
  {_validation_table(view)}
  <h2>审批链</h2>
  {_workflow_table(view)}
  <div class="sign"><div>申请人签字</div><div>审批人签字</div><div>日期</div></div>
  <div class="footer">本页由 flow-agent 生成，数据为自造/脱敏演示数据；打印或另存 PDF 即为所见预览。</div>
</div>
</body></html>"""


def render_leave_template() -> str:
    fields = {
        "leave_type": "ANNUAL",
        "start_date": "2026-11-30",
        "end_date": "2026-12-01",
        "start_period": "FULL",
        "end_period": "FULL",
        "duration_days": 2,
        "reason": "回老家处理家事",
        "handover_actor_id": "10020",
    }
    view = {
        "formType": "LEAVE",
        "draftNo": "DRF-DEMO-LEAVE",
        "requestNo": None,
        "status": "DRAFT",
        "fields": fields,
        "validation": [],
        "workflow": [],
        "evidence": [],
    }
    return render_request(view)


def render_contract_template() -> str:
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>物业服务合同 · 标准预览</title>
<style>{_base_css()}
.contract p {{ font-size: 12.5px; line-height: 2; text-indent: 2em; margin: 6px 0; }}
.contract h2 {{ border-left: 0; padding-left: 0; font-size: 13px; margin-top: 18px; }}
.parties {{ font-size: 13px; line-height: 2.1; margin: 10px 0 18px; }}
.parties b {{ display: inline-block; width: 92px; }}
</style></head>
<body>
{_toolbar('物业服务合同 · 标准模板预览')}
<div class="page contract">
  <div class="org">示例物业服务中心 · 合同范本</div>
  <h1>物业服务合同</h1>
  <div class="subtitle">标准合同模板预览 · 演示数据，不构成真实合同</div>
  <div class="parties">
    <div><b>甲方（委托方）：</b>示例业主委员会</div>
    <div><b>乙方（受托方）：</b>示例物业服务有限公司</div>
    <div><b>项目名称：</b>示例花园项目</div>
    <div><b>合同编号：</b>HT-2026-0001</div>
  </div>
  <h2>第一条 服务内容</h2>
  <p>乙方按照本合同约定，为甲方提供房屋共用部位、共用设施设备的维修、养护、运行和管理服务，包括客服、秩序维护、环境保洁、绿化养护和工程维修。</p>
  <h2>第二条 服务期限</h2>
  <p>本合同服务期限为 2026 年 1 月 1 日至 2026 年 12 月 31 日。期满前 30 日，双方可协商续签。</p>
  <h2>第三条 服务费用</h2>
  <p>物业服务费按建筑面积每月每平方米 2.80 元计收，甲方应于每月 10 日前支付上月费用。逾期支付的，按日万分之五承担违约金。</p>
  <h2>第四条 双方权利义务</h2>
  <p>甲方应配合乙方开展服务，及时确认维修事项；乙方应建立 24 小时值班制度，接到报修后 30 分钟内响应，一般故障 4 小时内处理完毕。</p>
  <h2>第五条 安全与应急</h2>
  <p>遇台风、暴雨、火灾等突发事件，乙方应立即启动应急预案，组织人员处置并向甲方报告，不得擅自离岗。</p>
  <h2>第六条 保密</h2>
  <p>双方对履约过程中知悉的业主信息、经营数据承担保密义务，未经对方书面同意不得向第三方披露。</p>
  <h2>第七条 违约责任</h2>
  <p>任何一方违反本合同约定，应承担继续履行、采取补救措施或赔偿损失等违约责任；因不可抗力导致不能履行的，及时通知并协商处理。</p>
  <h2>第八条 争议解决</h2>
  <p>因本合同发生争议，双方应友好协商；协商不成的，提交项目所在地人民法院诉讼解决。</p>
  <h2>第九条 合同生效</h2>
  <p>本合同一式肆份，甲乙双方各执贰份，自双方盖章之日起生效。</p>
  <div class="sign"><div>甲方盖章</div><div>乙方盖章</div><div>签订日期</div></div>
  <div class="footer">标准合同模板预览 · 仅用于演示排版与阅读体验，不包含真实公司、业主或条款。</div>
</div>
</body></html>"""


def _recent_rows(recent: list[dict[str, Any]] | None) -> str:
    rows = []
    for item in recent or []:
        key = item.get("requestNo") or item.get("draftNo") or ""
        kind = "requests" if item.get("requestNo") else "drafts"
        form_type = item.get("formType") or "LEAVE"
        status = VALUE_LABELS["STATUS"].get(item.get("status"), item.get("status"))
        rows.append(
            "<tr>"
            f"<td>{_esc(FORM_TITLES.get(form_type, form_type))}</td>"
            f"<td>{_esc(summary_for(item))}</td>"
            f"<td>{_esc(status)}</td>"
            f'<td><a href="/preview/{kind}/{_esc(key)}">打开预览</a></td>'
            "</tr>"
        )
    if not rows:
        return "<p>暂无单据。</p>"
    return (
        "<table><thead><tr><th>类型</th><th>摘要</th><th>状态</th><th>预览</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def render_index(recent: list[dict[str, Any]] | None = None) -> str:
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>单据预览目录</title>
<style>{_base_css()}
.cards {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 16px; }}
.card {{ border: 1px solid #cbd5e1; border-radius: 8px; padding: 14px; background: #f8fafc; }}
.card h3 {{ margin: 0 0 6px; font-size: 15px; }}
.card p {{ font-size: 12px; color: #64748b; line-height: 1.7; margin: 0 0 10px; }}
.card a {{ color: #1d4ed8; font-size: 13px; }}
</style></head>
<body>
{_toolbar('单据预览目录')}
<div class="page">
  <div class="org">示例物业服务中心 · 协同办公</div>
  <h1>单据预览</h1>
  <div class="subtitle">标准合同、请假单与业务单据的“所见即所得”预览</div>
  <div class="cards">
    <div class="card"><h3>请假申请单</h3><p>标准请假表单：假种、日期、时段、天数、原因、交接人、审批链。</p><a href="/preview/templates/leave">打开预览 →</a></div>
    <div class="card"><h3>物业服务合同</h3><p>标准合同模板：甲乙方、服务内容、期限、费用、违约与签署页。</p><a href="/preview/templates/contract">打开预览 →</a></div>
    <div class="card"><h3>业务单据（动态）</h3><p>对话生成草稿后，使用 <code>/preview/drafts/{{draftNo}}</code> 打开；提交后用 <code>/preview/requests/{{requestNo}}</code>。</p></div>
    <div class="card"><h3>打印 / PDF</h3><p>预览页顶部提供“打印 / 另存 PDF”，按 A4 排版，可直接给申请人或审批人看。</p></div>
  </div>
  <h2>最近单据</h2>
  {_recent_rows(recent)}
  <div class="footer">演示数据全部自造/脱敏；不包含真实公司、业主或员工信息。</div>
</div>
</body></html>"""
