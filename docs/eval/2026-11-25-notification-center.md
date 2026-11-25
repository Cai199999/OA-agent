# 底座站内通知中心（2026-11-25）

> 目标：把“提交后通知审批人、审批后通知申请人”做成底座通用能力，
> 不让每个业务 Agent 各自实现站内信、未读和实时推送。

## 1. 结论

- 底座新增 `wa_notification`（Flyway V13）与通知中心 API。
- 外部 Agent 通过内部令牌写入通知，接收人用稳定的 `actorId`。
- 登录用户在底座顶栏看到通知铃铛、未读角标、通知列表与“全部已读”。
- 支持 SSE 实时推送；断线后前端自动重连，另有 30 秒轮询兜底。
- OA 在提交、逐级审批、通过/驳回/退回时调用底座通知中心。
- 验证：OA `pytest` 139/139；底座 `mvn test` 80/80；真实 HTTP 链路通过。

## 2. 底座能力

### 2.1 表

`wa_notification`：

| 字段 | 说明 |
|---|---|
| `notification_no` | 通知编号 `ntf_...` |
| `recipient_actor_id` | 接收人 actorId |
| `tenant_id` | 租户（默认 `0`） |
| `source_agent` | 来源 Agent，如 `oa-entry-agent` |
| `category` | `OA_TODO` / `OA_RESULT` / `SYSTEM` 等 |
| `title` / `content` | 标题与正文 |
| `link_url` | 点击跳转地址（OA 工作台/预览） |
| `biz_type` / `biz_id` | 业务关联 |
| `dedup_key` | 幂等键，唯一索引 |
| `status` / `read_at` | `UNREAD` / `READ` |

### 2.2 API

用户侧（JWT）：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/notifications?status=UNREAD&limit=20` | 当前用户通知列表 + 未读数 |
| GET | `/api/v1/notifications/unread-count` | 未读数 |
| POST | `/api/v1/notifications/{no}/read` | 标记单条已读 |
| POST | `/api/v1/notifications/read-all` | 全部已读 |
| GET | `/api/v1/notifications/stream` | SSE 实时通知流 |

Agent 侧（内部令牌 `X-Internal-Token`）：

```http
POST /api/v1/internal/notifications
X-Internal-Token: <NOTIFY_INTERNAL_TOKEN>
Content-Type: application/json

{
  "recipientActorId": "20002",
  "sourceAgent": "oa-entry-agent",
  "category": "OA_TODO",
  "title": "OA 待办：请假申请单",
  "content": "单据 LV-20261125-0007 等待您审批",
  "linkUrl": "http://127.0.0.1:8810/workbench?actorId=20002",
  "bizType": "OA_REQUEST",
  "bizId": "LV-20261125-0007",
  "dedupKey": "oa:submitted:LV-20261125-0007:1"
}
```

- 令牌为空时内部接口拒绝写入；
- `dedupKey` 唯一，重复写入返回已有记录；
- 底座不解释业务角色，只按 `recipientActorId` 投递。

### 2.3 前端

- 顶栏铃铛 + 红色未读角标；
- 下拉列表显示标题、正文、来源、时间；
- 未读高亮，点击标记已读并打开业务链接；
- “全部已读”；
- 设置中的“接收站内通知”开关控制轮询/SSE；
- SSE 用 `fetch` 携带 `Authorization`，避免 EventSource 不能加头的限制。

## 3. OA 集成

`RequestService` 在事务提交后调用 `Notifier`：

| 业务节点 | 接收人 | category | dedupKey |
|---|---|---|---|
| 提交 | 当前审批节点 actorId | `OA_TODO` | `oa:submitted:{requestNo}:{seq}` |
| 中间节点通过 | 下一审批节点 actorId | `OA_TODO` | `oa:submitted:{requestNo}:{seq}` |
| 最终通过 | 申请人 | `OA_RESULT` | `oa:decided:{requestNo}:APPROVED` |
| 驳回 | 申请人 | `OA_RESULT` | `oa:decided:{requestNo}:REJECTED` |
| 退回修改 | 申请人 | `OA_RESULT` | `oa:decided:{requestNo}:RETURNED` |

- 通知失败不影响单据主流程；底座按 dedupKey 去重，可安全重试。
- 链接：待办进 `http://127.0.0.1:8810/workbench?actorId=...`，结果进 A4 预览。
- 测试环境（`APP_ENV=test`）或未配置 `BASE_NOTIFY_TOKEN` 时自动不发送。

## 4. 验证

```bash
# OA
cd /home/admin1/Workspace/wuye-agent/flow-agent
PYTHONPATH=src .venv/bin/pytest -q          # 139 passed

# 底座
cd /home/admin1/Workspace/wuye-agent/apps/java-bff
mvn -q test                                  # 80 passed
```

真实链路：

1. `worker` 发起请假；
2. 底座 `senior` 账号未读 +1，通知标题“OA 待办：请假申请单”；
3. `senior` 在 `/workbench` 通过；
4. `worker` 未读 +1，通知“OA 审批结果：请假申请单，已通过，意见：同意”，链接到 A4 预览；
5. SSE 实时流收到 `event: notification`。

## 5. 边界

- 底座只做通用通知，不保存 OA 审批链；业务节点由 OA 决定。
- 通知接收人是 `actorId`；没有底座账号的岗位（如 `30010`）能收到记录，
  但只能在工作台查看，不能登录底座铃铛。
- 未做邮件/短信/微信/Webhook；当前是站内通知 + SSE。
- SSE 连接在单进程内存中；多实例部署需要 Redis Pub/Sub 或消息总线。
- 内部接口令牌为空时拒绝写入，避免默认开放。
