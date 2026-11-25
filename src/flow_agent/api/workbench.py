"""OA 审批工作台。

开发模式可用身份下拉框模拟不同层级；生产模式（WORKBENCH_AUTH_ENABLED=true）
必须先登录底座，actorId 由底座登录态决定，只有底座 ADMIN 可切换演示身份。
"""

from __future__ import annotations

import html
from urllib.parse import parse_qs, quote, urlencode

import httpx
from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse

from flow_agent.common.errors import OaError
from flow_agent.config import get_settings
from flow_agent.preview.renderer import FORM_TITLES, preview_url, summary_for
from flow_agent.services.attachments import AttachmentService
from flow_agent.services.identity import IdentityService
from flow_agent.services.request_service import RequestService

router = APIRouter(prefix="/workbench", tags=["workbench"])

COOKIE_NAME = "oa_workbench_token"

STATUS_LABELS = {
    "DRAFT": "草稿",
    "PENDING_APPROVAL": "审批中",
    "APPROVED": "已通过",
    "REJECTED": "已驳回",
    "RETURNED": "已退回",
    "CANCELLED": "已取消",
}


def _esc(value: object) -> str:
    return html.escape("" if value is None else str(value))


def _auth_enabled() -> bool:
    return get_settings().workbench_auth_enabled


def _base_login(username: str, password: str) -> dict | None:
    settings = get_settings()
    try:
        response = httpx.post(
            f"{settings.base_api_base_url}/api/v1/auth/login",
            json={"username": username, "password": password},
            timeout=3.0,
        )
        if response.status_code != 200:
            return None
        body = response.json()
        if body.get("code") != "OK":
            return None
        return body.get("data") or {}
    except (httpx.HTTPError, ValueError):
        return None


def _base_me(token: str) -> dict | None:
    settings = get_settings()
    try:
        response = httpx.get(
            f"{settings.base_api_base_url}/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
            timeout=2.0,
        )
        if response.status_code != 200:
            return None
        body = response.json()
        return (body.get("data") or {}).get("user")
    except (httpx.HTTPError, ValueError):
        return None


def _login_page(error: str | None = None) -> str:
    error_html = f'<div class="error">{_esc(error)}</div>' if error else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>OA 工作台登录</title>
<style>
  body {{ margin:0; min-height:100vh; display:grid; place-items:center;
         background:#f7f8fa; font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif; }}
  .card {{ width:360px; background:#fff; border:1px solid #e5e7eb; border-radius:14px;
          padding:28px; box-shadow:0 12px 30px rgba(15,23,42,.06); }}
  h1 {{ font-size:18px; margin:0 0 6px; }}
  p {{ color:#6b7280; font-size:12px; margin:0 0 18px; line-height:1.6; }}
  label {{ display:block; font-size:12px; color:#374151; margin:12px 0 6px; }}
  input {{ width:100%; box-sizing:border-box; padding:10px 12px; border:1px solid #d1d5db;
          border-radius:8px; font-size:14px; }}
  button {{ width:100%; margin-top:18px; padding:11px; border:0; border-radius:9px;
           background:#1d4ed8; color:#fff; font-size:14px; cursor:pointer; }}
  .error {{ background:#fef2f2; color:#991b1b; border:1px solid #fecaca;
           padding:9px 11px; border-radius:8px; font-size:12px; margin-bottom:8px; }}
  .hint {{ margin-top:14px; font-size:11px; color:#9ca3af; }}
</style></head>
<body>
  <form class="card" method="post" action="/workbench/login">
    <h1>OA 审批工作台</h1>
    <p>使用底座账号登录。OA 只接收登录态中的 actorId，不接受手工伪造身份。</p>
    {error_html}
    <label>用户名</label>
    <input name="username" autocomplete="username" required>
    <label>密码</label>
    <input name="password" type="password" autocomplete="current-password" required>
    <button type="submit">登录</button>
    <div class="hint">开发账号：worker / worker123 · senior / senior123 · admin / admin123</div>
  </form>
</body></html>"""


def _identity_options(bindings: list[dict], selected: str) -> str:
    options = []
    for item in bindings:
        actor = item["actorId"]
        labels = " / ".join(item.get("businessRoleLabels") or [])
        text = f"{actor} · {item['display_name']}（{labels or '未分配'}）"
        selected_attr = " selected" if actor == selected else ""
        options.append(
            f'<option value="{_esc(actor)}"{selected_attr}>{_esc(text)}</option>'
        )
    return "".join(options)


def _rows(items: list[dict], actor_id: str, actionable: bool) -> str:
    if not items:
        return (
            '<tr><td colspan="6" class="empty">'
            + ("暂无待办" if actionable else "暂无申请")
            + "</td></tr>"
        )
    rows = []
    for view in items:
        key = view.get("requestNo") or view.get("draftNo") or ""
        form_type = view.get("formType") or "LEAVE"
        title = FORM_TITLES.get(form_type, "单据审批单")
        status = STATUS_LABELS.get(view.get("status"), view.get("status") or "")
        link = preview_url(key, "requests" if view.get("requestNo") else "drafts")
        applicant = view.get("applicantActorId") or "-"
        actions = ""
        if actionable:
            actions = f"""
            <form class="act" method="get" action="/workbench/act">
              <input type="hidden" name="actorId" value="{_esc(actor_id)}">
              <input type="hidden" name="requestNo" value="{_esc(key)}">
              <input type="text" name="comment" placeholder="审批意见（驳回/退回必填）">
              <button name="action" value="approve" class="ok">通过</button>
              <button name="action" value="reject" class="danger">驳回</button>
              <button name="action" value="return" class="warn">退回修改</button>
            </form>
            """
        rows.append(
            f"""
            <tr>
              <td><b>{_esc(title)}</b><div class="muted">{_esc(key)}</div></td>
              <td>{_esc(summary_for(view))}</td>
              <td>{_esc(applicant)}</td>
              <td><span class="badge">{_esc(status)}</span></td>
              <td><a href="{_esc(link)}" target="_blank">预览单据</a></td>
              <td>{actions}</td>
            </tr>
            """
        )
    return "".join(rows)


def _header_identity(
    bindings: list[dict], actor_id: str, user: dict | None, can_switch: bool
) -> str:
    if can_switch:
        return f"""
  <form method="get" action="/workbench">
    <span class="muted">当前身份</span>
    <select name="actorId" onchange="this.form.submit()">
      {_identity_options(bindings, actor_id)}
    </select>
    {_logout_link(user)}
  </form>"""
    name = (user or {}).get("displayName") or (user or {}).get("username") or "当前账号"
    return f"""
  <div class="who" style="margin-left:auto">
    <div><b>{_esc(name)}</b><span class="muted">actorId {_esc(actor_id)}</span></div>
    {_logout_link(user)}
  </div>"""


def _logout_link(user: dict | None) -> str:
    if not _auth_enabled():
        return ""
    return '<a class="logout" href="/workbench/logout">退出登录</a>'


def _page(
    actor_id: str,
    message: str | None = None,
    user: dict | None = None,
    can_switch: bool = True,
) -> str:
    identity = IdentityService()
    bindings = identity.list_bindings()
    if not bindings:
        return (
            "<html><body style='font-family:sans-serif;padding:40px'>"
            "<h2>身份矩阵尚未初始化</h2>"
            "<p>请先执行 <code>alembic upgrade head</code> 并重启 OA 服务。</p>"
            "</body></html>"
        )
    valid_actors = {item["actorId"] for item in bindings}
    if actor_id not in valid_actors:
        if _auth_enabled():
            return _login_page(
                f"底座账号 actorId={actor_id} 尚未绑定 OA 身份，请联系管理员。"
            )
        actor_id = bindings[0]["actorId"]
    profile = identity.profile(actor_id)
    service = RequestService()
    try:
        todos = service.list_todos(actor_id)
    except Exception:  # noqa: BLE001 - 工作台不应因单次查询异常不可用
        todos = []
    try:
        mine = service.list_my_requests(actor_id)
    except Exception:  # noqa: BLE001
        mine = []
    labels = " / ".join(profile.get("businessRoleLabels") or []) or "未分配"
    banner = f'<div class="banner">{_esc(message)}</div>' if message else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>OA 审批工作台</title>
<style>
  :root {{ --ink:#1f2937; --muted:#6b7280; --line:#e5e7eb; --bg:#f7f8fa; --brand:#1d4ed8; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--ink);
         font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; }}
  header {{ background:#fff; border-bottom:1px solid var(--line); padding:18px 32px;
            display:flex; align-items:center; gap:24px; flex-wrap:wrap; }}
  header h1 {{ font-size:18px; margin:0; }}
  header .sub {{ color:var(--muted); font-size:13px; }}
  header form {{ margin-left:auto; display:flex; gap:8px; align-items:center; }}
  select, input[type=text] {{ padding:7px 10px; border:1px solid #d1d5db; border-radius:6px;
                              background:#fff; font-size:13px; }}
  main {{ padding:24px 32px; max-width:1400px; margin:0 auto; }}
  .card {{ background:#fff; border:1px solid var(--line); border-radius:10px;
           padding:18px 20px; margin-bottom:20px; }}
  .who {{ display:flex; gap:28px; flex-wrap:wrap; font-size:13px; }}
  .who b {{ display:block; font-size:15px; margin-bottom:4px; }}
  .muted {{ color:var(--muted); font-size:12px; }}
  .badge {{ display:inline-block; padding:2px 9px; border-radius:999px;
            background:#eef2ff; color:#3730a3; font-size:12px; }}
  h2 {{ font-size:15px; margin:0 0 12px; }}
  table {{ width:100%; border-collapse:collapse; }}
  th, td {{ text-align:left; padding:10px 8px; border-bottom:1px solid var(--line);
            vertical-align:top; font-size:13px; }}
  th {{ color:var(--muted); font-weight:600; font-size:12px; }}
  .empty {{ color:var(--muted); text-align:center; padding:28px; }}
  .act {{ display:flex; gap:6px; align-items:center; flex-wrap:wrap; }}
  .act input[type=text] {{ width:180px; }}
  button {{ border:0; border-radius:6px; padding:7px 11px; cursor:pointer;
            font-size:12px; color:#fff; }}
  button.ok {{ background:#15803d; }}
  button.danger {{ background:#b91c1c; }}
  button.warn {{ background:#b45309; }}
  .banner {{ background:#ecfdf5; border:1px solid #a7f3d0; color:#065f46;
             padding:10px 14px; border-radius:8px; margin-bottom:16px; }}
  a {{ color:var(--brand); text-decoration:none; }}
  .logout {{ margin-left:12px; font-size:12px; }}
  .flow {{ font-size:12px; color:var(--muted); margin-top:8px; line-height:1.7; }}
  .flow code {{ background:#f3f4f6; padding:1px 5px; border-radius:4px; }}
</style>
</head>
<body>
<header>
  <div>
    <h1>OA 审批工作台</h1>
    <div class="sub">按“层级账号”查看待办并现场审批；身份由 OA 本地矩阵解析，不信任外部角色头</div>
  </div>
  {_header_identity(bindings, actor_id, user, can_switch)}
</header>
<main>
  {banner}
  <div class="card">
    <div class="who">
      <div><b>{_esc(profile.get('display_name'))}</b>
           <span class="muted">actorId {_esc(actor_id)}</span></div>
      <div><b>{_esc(profile.get('dept_id'))}</b><span class="muted">部门</span></div>
      <div><b>{_esc(profile.get('position_id'))}</b><span class="muted">岗位</span></div>
      <div><b>{_esc(profile.get('project_id') or '—')}</b><span class="muted">项目</span></div>
      <div><b>{_esc(labels)}</b><span class="muted">业务角色层级</span></div>
      <div><b>{_esc(profile.get('clearance'))}</b><span class="muted">密级</span></div>
      <div><b>{_esc(profile.get('approver_actor_id') or '—')}</b><span class="muted">直属审批人</span></div>
    </div>
    <div class="flow">
      规则：<code>actorId</code> 是跨 Agent 的稳定身份键；OA 用 <code>fa_user_binding</code>
      本地映射员工、项目、审批链与业务角色。底座角色（ADMIN/WORKER/USER）不等于 OA 业务角色。
    </div>
  </div>

  <div class="card">
    <h2>我的待办（{len(todos)}）</h2>
    <table>
      <thead><tr><th>单据</th><th>摘要</th><th>申请人</th><th>状态</th><th>预览</th><th>审批</th></tr></thead>
      <tbody>{_rows(todos, actor_id, True)}</tbody>
    </table>
  </div>

  <div class="card">
    <h2>我发起的（{len(mine)}）</h2>
    <table>
      <thead><tr><th>单据</th><th>摘要</th><th>申请人</th><th>状态</th><th>预览</th><th></th></tr></thead>
      <tbody>{_rows(mine, actor_id, False)}</tbody>
    </table>
  </div>
</main>
</body>
</html>"""


def _request_identity(
    request: Request, requested_actor: str | None
) -> tuple[str | None, dict | None, bool]:
    """返回 (actorId, 底座用户, 是否可切换身份)。"""

    if not _auth_enabled():
        return requested_actor or "20002", None, True
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None, None, False
    user = _base_me(token)
    if not user:
        return None, None, False
    actor = str(user.get("actorId") or "")
    is_admin = "ADMIN" in (user.get("roles") or [])
    if is_admin and requested_actor:
        actor = requested_actor
    return actor, user, is_admin


@router.get("", response_class=HTMLResponse)
def index(
    request: Request,
    actorId: str | None = Query(default=None),
    message: str | None = Query(default=None),
) -> str:
    actor, user, can_switch = _request_identity(request, actorId)
    if actor is None:
        return _login_page()
    return _page(actor, message, user, can_switch)


@router.get("/login", response_class=HTMLResponse)
def login_page() -> str:
    return _login_page()


@router.post("/login")
async def login_submit(request: Request) -> HTMLResponse:
    body = (await request.body()).decode("utf-8", errors="ignore")
    form = parse_qs(body)
    username = (form.get("username") or [""])[0].strip()
    password = (form.get("password") or [""])[0]
    result = _base_login(username, password) if username and password else None
    if not result or not result.get("accessToken"):
        return HTMLResponse(
            _login_page("用户名或密码错误，或底座不可达"), status_code=401
        )
    response = RedirectResponse(url="/workbench", status_code=303)
    response.set_cookie(
        COOKIE_NAME,
        result["accessToken"],
        max_age=28800,
        httponly=True,
        samesite="lax",
        path="/workbench",
    )
    return response


@router.get("/logout")
def logout() -> RedirectResponse:
    response = RedirectResponse(url="/workbench/login", status_code=303)
    response.delete_cookie(COOKIE_NAME, path="/workbench")
    return response


@router.get("/attachments/{attachment_no}")
def download_attachment(
    attachment_no: str,
    request: Request,
    actorId: str | None = Query(default=None),
) -> StreamingResponse:
    actor, user, _ = _request_identity(request, actorId)
    if _auth_enabled() and (actor is None or user is None):
        return RedirectResponse(url="/workbench/login", status_code=303)
    if actor is None:
        actor = "20002"
    meta, stream = AttachmentService().open_download(attachment_no, actor)
    filename = quote(meta["fileName"])
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
        "X-Content-Type-Options": "nosniff",
        "Content-Length": str(meta["sizeBytes"]),
    }
    return StreamingResponse(
        stream, media_type="application/octet-stream", headers=headers
    )


@router.get("/act")
def act(
    request: Request,
    actorId: str,
    requestNo: str,
    action: str,
    comment: str | None = None,
) -> RedirectResponse:
    resolved, user, is_admin = _request_identity(request, actorId)
    if _auth_enabled():
        if user is None or resolved is None:
            return RedirectResponse(url="/workbench/login", status_code=303)
        if not is_admin and resolved != actorId:
            raise OaError("FORBIDDEN", "只能处理自己的待办", 403)
        actorId = resolved
    service = RequestService()
    status = None
    try:
        if action == "approve":
            status = service.approve(requestNo, actorId, comment)["status"]
        elif action == "reject":
            status = service.reject(requestNo, actorId, comment)["status"]
        elif action == "return":
            status = service.return_for_revision(requestNo, actorId, comment)["status"]
        else:
            raise OaError("VALIDATION_ERROR", f"未知动作：{action}", 400)
        message = f"{requestNo} 已处理，当前状态：{STATUS_LABELS.get(status, status)}"
    except OaError as exc:
        message = f"处理失败：{exc.message}"
    query = urlencode({"actorId": actorId, "message": message})
    return RedirectResponse(url=f"/workbench?{query}", status_code=303)
