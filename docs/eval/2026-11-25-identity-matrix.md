# 层级账号矩阵与跨 Agent 身份传递（2026-11-25）

> 目标：把“管理员 / 物业普通员工 / 物业高级员工 / 施工工人 / 监理 / 租户”
> 建成可登录、可审批、可跨 Agent 传递的层级账号，而不是给某个具体人写死身份。

## 1. 结论

- OA 侧新增 `fa_user_binding`（Alembic `9c1a7d2e4b60`），用 `actorId` 派生
  工号、部门、项目、岗位、密级、审批人和业务角色。
- 底座新增 `senior` / `contractor` / `supervisor` 三个层级演示账号；
  `worker2` / `user2` 作为普通员工、租户层级的第二人，证明层级可挂多人。
- 底座动态 Agent 调用改为透传当前登录用户的真实角色与租户；
  后台任务无登录态时才回退到端点配置。
- OA 仍不信任 `X-Actor-Roles`，只用 `X-Actor-Id` 查本地绑定，避免底座角色提权。
- 新增 `/workbench` 审批工作台，可切换层级身份、查看待办、通过/驳回/退回并打开 A4 预览。
- 验证：OA `pytest` 137/137；底座 `mvn test` 77/77；
  worker 发起 → 高级员工审批的完整链路通过。

## 2. 身份矩阵

| 层级 | 底座账号 | actorId | OA 角色 | 说明 |
|---|---|---|---|---|
| 管理员 | `admin/admin123` | `10001` | `ADMIN`, `OA_ADMIN` | 全量权限；密级 `SECRET` |
| 物业普通员工 | `worker/worker123` | `10002` | `PROPERTY_STAFF`, `OA_APPLICANT` | 发起 OA；直属审批人 `20002` |
| 物业普通员工（第二人） | `worker2/worker2123` | `10004` | `PROPERTY_STAFF`, `OA_APPLICANT` | 同一层级的另一账号 |
| 租户/用户 | `user/user123` | `10003` | `TENANT`, `OA_APPLICANT` | 上报诉求；密级 `PUBLIC` |
| 租户/用户（第二人） | `user2/user2123` | `10005` | `TENANT`, `OA_APPLICANT` | 同一层级的另一账号 |
| 物业高级员工 | `senior/senior123` | `20002` | `PROPERTY_SENIOR`, `OA_APPROVER` | 审批普通员工 OA |
| 施工工人 | `contractor/contractor123` | `20003` | `CONTRACTOR` | 接单/处理/反馈 |
| 监理 | `supervisor/supervisor123` | `20004` | `SUPERVISOR` | 审批工单完成 |
| 项目经理 | 工作台模拟 | `30010` | `PROPERTY_MANAGER`, `OA_APPROVER` | 二级审批 |
| 部门负责人 | 工作台模拟 | `30011` | `OA_DEPT_HEAD` | 长链路审批 |
| HR / 区域 / 领导 | 工作台模拟 | `30012`–`30014` | `OA_HR` / `OA_REGION` / `OA_LEADER` | 长链路审批 |

角色是层级，不是人：同一层级可以挂多个 `actorId`，只需在 `fa_user_binding`
增加记录，不需要改审批规则或 Agent 代码。

## 3. 实现

### 3.1 OA 本地绑定

- 表：`fa_user_binding`，字段包含 `actor_id`、工号、部门、项目、岗位、
  直属审批人/部门负责人/HR/领导、密级、业务角色 JSON、启用状态。
- 服务：`IdentityService.seed_defaults / resolve / employee_binding / profile / bind / list_bindings`。
- 启动时幂等补种；表未迁移时静默跳过，不影响服务启动。
- 七个单据域共用同一绑定：请假、公文、会议室、用印、采购、公告、归档
  不再各自硬编码“物业综合部 / 综合主管 / 10010”。
- `oa.profile.get` 返回业务角色与中文层级；`oa.profile.bind` 写回数据库，
  不再只存在进程内存。
- 草稿输出新增 `applicant`，审批人/申请人看到的身份信息一致。

### 3.2 跨 Agent 传递

- 稳定键：`actorId`（底座 `AuthUser.actorId()`）。
- 底座 `HttpAgentSupport` 在请求线程有登录态时发送：
  - `X-Actor-Id`：真实 Actor；
  - `X-Actor-Roles`：当前登录用户的真实角色（排序后逗号分隔）；
  - `X-Tenant-Id`：当前登录用户租户。
- 后台任务/无登录态：回退到安装时配置，保持原有兼容性。
- OA 侧仍忽略 `X-Actor-Roles`，只消费 `X-Actor-Id`；其他 Agent 可以按自己的
  绑定表决定是否使用角色声明。
- 不共享用户表、不共享库：底座 `wa_*` 与 OA `fa_*` 各自维护。

### 3.3 审批工作台

`http://127.0.0.1:8810/workbench`

- 下拉切换层级身份（`actorId`）；
- 展示姓名、部门、岗位、项目、业务角色、密级、直属审批人；
- “我的待办”支持通过、驳回、退回修改；驳回/退回必须填意见；
- 每条单据可直接打开 A4 预览；
- “我发起的”查看本人单据状态。

## 4. 验证

```bash
# OA
cd /home/admin1/Workspace/wuye-agent/flow-agent
PYTHONPATH=src .venv/bin/pytest -q          # 137 passed

# 底座
cd /home/admin1/Workspace/wuye-agent/apps/java-bff
mvn -q test                                  # 77 passed

# 层级账号登录
for u in senior:senior123 contractor:contractor123 supervisor:supervisor123; do
  curl -s -X POST http://127.0.0.1:8600/api/v1/auth/login \
    -H 'Content-Type: application/json' \
    -d "{\"username\":\"${u%%:*}\",\"password\":\"${u##*:}\"}"
done

# worker 发起请假 → 高级员工待办
curl -s -X POST http://127.0.0.1:8810/agent/v1/tasks \
  -H "X-Internal-Token: $OA_INTERNAL_TOKEN" \
  -H 'X-Actor-Id: 10002' -H 'Content-Type: application/json' \
  -d '{"taskType":"oa.request.draft","input":{"text":"下周一请一天事假，家里有事"}}'

curl -s 'http://127.0.0.1:8810/api/v1/oa/todos?actorId=20002'
```

实际结果：

- worker 草稿的 `applicant` 为 `E1002 / 客服部 / 物业普通员工`；
- 审批链第一节点为 `20002`（高级员工），不是旧的 `10010`；
- 高级员工工作台通过后，单据状态变 `APPROVED`，待办清零；
- base 聊天以 `senior` 登录发“帮我请一天事假”，OA 草稿的 `applicant.actorId=20002`，
  证明底座身份已透传到 OA。

## 5. 边界

- 底座账号只用于本地演示；密码仅限开发环境。
- `30010`–`30014` 是“岗位层级”占位，不是真实员工；生产应接组织架构/SSO。
- 工作台未加登录态，只监听 `127.0.0.1:8810`，用于本机验收。
- 未实现签名身份断言（HMAC/JWT）；当前依赖内部令牌 + `actorId`。
  若跨主机部署，下一步应加签名断言与防重放。
- 未改共享 MySQL/Redis/MinIO 配置；OA 仍只写 `flow_agent_db`。
