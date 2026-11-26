# flow-agent

**物业行业协同办公入口 Agent：先做请假 + 公文/事项，再扩常见 OA 业务**

> 非结构化输入 → 结构化单据 → 硬规则校验 → 缺失追问 → 人工确认 → 落库 → 字段级证据 → 回放评测。

当前状态：**S8 + R4 + A4 预览 + 层级账号矩阵 + 底座通知中心 + P0 生产化加固 + 附件与压测 + OA 1.1.0 Skills 完成（2026-11-26）**。底座 `base-v1.1-2026-11-24` 已冻结；范围与边界已冻结（`docs/09`）；S0 骨架、S1 请假域、R1/R2/R3/R4 迭代、S3 持久化与审批链、S4 公文/事项域、S5 底座接入、S6 P2 三域、S7 检索/沉淀/Outbox、S8 P3 公告/归档/通讯录/看板 + 自然语言抽取与底座路由均已跑通；新增标准合同/请假单与动态单据的 A4 预览；新增层级账号矩阵与 `/workbench` 审批工作台；新增底座站内通知中心（未读、已读、SSE 实时推送）并在 OA 提交/审批节点接入；新增签名身份断言、工作台登录、Canonical 任务持久化、Outbox 自动重试、限流、指标与备份脚本；新增 MinIO 附件上传/下载、A4 附件区，以及 24 项安全测试与本机压测；OA 1.1.0 新增 12 个任务级 Skills，任务请求/视图支持 `skillId`，校验归属并落库。

评测：
- 请假 `leave-40`：R3 字段 **100%**、表单严格 **100%**、误放行 **0%**、追问 **0.25 轮**。
- 公文 `matter-40`：R3 字段 **95.56%**、文种 **100%**、误放行 **0%**、编号单测 **100%**。

S5：Agent Card + Canonical v1 + 内部令牌接入底座；安装、权限、20 条路由 19/20、确认提交、查询、取消、重启恢复、故障隔离、卸载全部验证；底座 101 E2E + 26 smoke 全过。

---

## 1. 这个项目要证明什么

一句话判断：

> OA 与工单是同一类系统的两种形态：非结构化输入 → 结构化表单 → 路由/审批 → 闭环。瓶颈在入口的“人肉翻译”。

本项目只做入口这一段，并且把它做成**可评测、可复盘、可迭代**的工程件：

- 模型只产出候选，规则层有一票否决权；
- 校验失败回退追问，不硬猜；
- 每个字段都有来源证据，人工改动留 diff；
- 同一套引擎跑两类单据，同一套指标并排比较。

## 2. 范围与顺序

先做两个高频闭环，再用同一管线扩域，让系统完整但不过度设计。

| 阶段 | 业务域 | 目标 |
|---|---|---|
| **P1** | 请假、事项/公文要素 | 跑通“入口翻译 + 规则 + 确认 + 审批 + 证据 + 评测” |
| **P2** | 会议室预约、用印申请、采购/维修立项、待办；制度/历史检索、知识沉淀、事件化 | 证明同一管线可复用，补上 OA 常见业务 |
| **P3** | 公告/通知、文档归档元数据、组织通讯录、看板；可选图谱/DPO Lite | 让演示路径完整，不追求生产深度 |

每个新域只加“Schema + 规则 + 抽取 + 评测”，不改生成/约束/确认/持久化主流程。
完整边界与不做的清单见 [`docs/09-业务范围与边界.md`](docs/09-业务范围与边界.md)。

明确不做：全自动提交、真实 OA 对接、组织架构同步、移动端、电子签章、通用 BPMN、通用 RAG 问答、多租户、真实公司数据。

## 3. 架构一图

```
主 Agent（底座，已冻结）
        │  Agent Card / Canonical v1（仅协议）
        ▼
┌─────────────────────────────────────────────┐
│ flow-agent                                  │
│                                             │
│  生成层  LangGraph：分类 → 抽取 → 追问 → 草稿 │
│      │  只产出候选，不做最终判定              │
│      ▼                                      │
│  约束层  纯 Python 函数：枚举/必填/编号/日期/  │
│          余额/权限/审批链/密级                │
│      │  一票否决，可单测                      │
│      ▼                                      │
│  确认层  草稿回显 + 人工修改 + 提交确认        │
│      │                                      │
│      ▼                                      │
│  持久层  单据 + 字段证据 + 审批节点 + 审计     │
│                                             │
│  评测层  回放集 → 指标 → 报告 → 迭代记录       │
└─────────────────────────────────────────────┘
```

## 4. 底座策略（两阶段）

**H 阶段：解冻做通用加固**

按决策，底座不再一次性冻结，而是先做三项**与 OA 无关**的通用加固：

| 编号 | 加固 | 目的 |
|---|---|---|
| H1 | Agent 注册持久化（`wa_agent_registry`） | 动态安装重启不丢 |
| H2 | Manifest 表单聚合（通用个人信息表单） | 个人中心可渲染多个 Agent 的 `forms.personalInfo` |
| H3 | Agent Card 权限声明与安装授权 | 外部 Agent 的能力可授权给非管理员 |

H1/H2/H3 已实现，H4 已完成（2026-11-25，77/77 + 26/26 + 101/101），底座已打 tag `base-v1.1-2026-11-24`。**OA 接入只消费 v1.1 的通用能力，不再改底座。**

**接入阶段：**

- `flow-agent/` 是独立 Git 仓库，已写入底座 `.git/info/exclude`，不进入底座版本。
- OA 的业务代码、规则、证据、评测全部在本项目内。
- 底座只提供通用能力，不包含任何 OA 业务逻辑。
- 加固方案详见 [`docs/08-底座通用加固方案.md`](docs/08-底座通用加固方案.md)。

## 5. 文档索引

| 文档 | 内容 |
|---|---|
| [`docs/memory/00_project_brief.md`](docs/memory/00_project_brief.md) | 项目 brief、判断、约束、状态 |
| [`docs/01-需求规格.md`](docs/01-需求规格.md) | 角色、范围、FR 验收标准、非功能需求、DoD |
| [`docs/02-架构设计.md`](docs/02-架构设计.md) | 分层、模块、时序、状态机、错误模型 |
| [`docs/03-数据模型.md`](docs/03-数据模型.md) | 表、字段、索引、证据结构、编号种子 |
| [`docs/04-评测与迭代.md`](docs/04-评测与迭代.md) | 回放集、指标口径、运行器、迭代协议、报告模板 |
| [`docs/05-底座接入与冻结.md`](docs/05-底座接入与冻结.md) | Agent Card、Canonical v1、安装/恢复、10 项验证清单 |
| [`docs/06-身份与鉴权.md`](docs/06-身份与鉴权.md) | 内部令牌、Actor、个人信息绑定、权限、威胁模型 |
| [`docs/07-路线图与验收.md`](docs/07-路线图与验收.md) | Sprint、演示脚本、面试叙事、风险 |
| [`docs/08-底座通用加固方案.md`](docs/08-底座通用加固方案.md) | H1 持久化 / H2 表单聚合 / H3 权限声明的设计与验收 |
| [`docs/09-业务范围与边界.md`](docs/09-业务范围与边界.md) | P1/P2/P3 业务范围、每域深度、明确不做、协议/数据/资源边界 |
| [`docs/eval/2026-11-25-r0.md`](docs/eval/2026-11-25-r0.md) | R0 纯模型基线：指标、坏例、R1 目标 |
| [`docs/eval/2026-11-25-r1-r2.md`](docs/eval/2026-11-25-r1-r2.md) | R1 规则门禁 / R2 LangGraph 追问：对比、坏例、结论 |
| [`docs/eval/2026-11-25-r3.md`](docs/eval/2026-11-25-r3.md) | R3 配置/日期归一化：满分结果、关键修复、结论 |
| [`docs/eval/2026-11-25-matter-r0-r3.md`](docs/eval/2026-11-25-matter-r0-r3.md) | 公文/事项 R0→R3：指标、规则、剩余问题 |
| [`docs/eval/2026-11-25-s5-base-integration.md`](docs/eval/2026-11-25-s5-base-integration.md) | S5 底座接入：10 项清单、路由、故障隔离、边界 |
| [`docs/eval/2026-11-25-s6-p2-domains.md`](docs/eval/2026-11-25-s6-p2-domains.md) | S6a P2 三域：会议室/用印/采购 Schema、规则、服务、待办 |
| [`docs/eval/2026-11-25-s6b-p2-extraction.md`](docs/eval/2026-11-25-s6b-p2-extraction.md) | S6b P2 自然语言抽取：三域 20 条回放、R0–R3、Canonical |
| [`docs/eval/2026-11-25-s6c-p2-base-routing.md`](docs/eval/2026-11-25-s6c-p2-base-routing.md) | S6c P2 底座路由：15/15、101 E2E、看板 byAgent |
| [`docs/eval/2026-11-25-s7-retrieval-outbox.md`](docs/eval/2026-11-25-s7-retrieval-outbox.md) | S7 三路检索、知识沉淀、Outbox 幂等消费 |
| [`docs/eval/2026-11-25-s8-p3-domains.md`](docs/eval/2026-11-25-s8-p3-domains.md) | S8 P3 公告/归档/通讯录/看板 |
| [`docs/eval/2026-11-25-s8b-p3-extraction.md`](docs/eval/2026-11-25-s8b-p3-extraction.md) | S8b 公告/归档自然语言抽取与底座路由 |
| [`docs/eval/2026-11-25-r4-strict-accuracy.md`](docs/eval/2026-11-25-r4-strict-accuracy.md) | R4 严格准确率打磨：五域对比与改动 |
| [`docs/eval/2026-11-25-preview-ui.md`](docs/eval/2026-11-25-preview-ui.md) | A4 单据/合同预览、打印/PDF、对话摘要 |
| [`docs/eval/2026-11-25-identity-matrix.md`](docs/eval/2026-11-25-identity-matrix.md) | 层级账号矩阵、跨 Agent 身份传递、审批工作台 |
| [`docs/eval/2026-11-25-notification-center.md`](docs/eval/2026-11-25-notification-center.md) | 底座站内通知、未读/已读、SSE 推送与 OA 接入 |
| [`docs/eval/2026-11-25-production-hardening.md`](docs/eval/2026-11-25-production-hardening.md) | P0 生产化加固：签名身份、任务持久化、Outbox 重试、限流、指标 |
| [`docs/eval/2026-11-25-attachments-load-security.md`](docs/eval/2026-11-25-attachments-load-security.md) | MinIO 附件、24 项安全测试、本机压测基线 |
| [`docs/eval/2026-11-25-chat-attachment-flow.md`](docs/eval/2026-11-25-chat-attachment-flow.md) | 对话框附件、主 Agent 解析/路由、子 Agent 处理与结构化验收 |
| [`docs/10-上线检查清单.md`](docs/10-上线检查清单.md) | P0 加固、生产必配、启动/备份/回滚、上线门禁 |
| [`docs/11-求职数字故事.md`](docs/11-求职数字故事.md) | 简历/面试用数字、故事线、追问回答、数字证据表 |
| [`docs/adr/0001-底座冻结与零改动接入.md`](docs/adr/0001-底座冻结与零改动接入.md) | 初版冻结决策（部分被 ADR 0002 取代） |
| [`docs/adr/0002-解冻与底座通用加固.md`](docs/adr/0002-解冻与底座通用加固.md) | 解冻决策、加固范围、重新冻结与验收 |
| [`docs/adr/0003-业务范围与完整度策略.md`](docs/adr/0003-业务范围与完整度策略.md) | P1/P2/P3 范围、完整度口径、物业定位、端口调整 |

## 6. A4 预览

预览页由 flow-agent 提供；底座 UI 读取 `previewUrl` 渲染“预览单据”按钮（仅前端静态资源，后端契约不变）。

| 页面 | 地址 |
|---|---|
| 预览目录（含最近单据） | `http://127.0.0.1:8810/preview` |
| 标准请假单 | `http://127.0.0.1:8810/preview/templates/leave` |
| 标准物业服务合同 | `http://127.0.0.1:8810/preview/templates/contract` |
| 动态草稿 | `http://127.0.0.1:8810/preview/drafts/{draftNo}` |
| 已提交单据 | `http://127.0.0.1:8810/preview/requests/{requestNo}` |

- A4 排版，顶部支持“打印 / 另存 PDF”。
- 动态单据会显示：单据要素、规则校验、审批链、签字栏；不展示字段证据。
- 全部为自造/脱敏演示数据。

### 审批工作台

`http://127.0.0.1:8810/workbench`

- 切换层级身份（管理员 / 普通员工 / 高级员工 / 施工工人 / 监理 / 租户 / 审批岗位）；
- 查看待办并现场通过、驳回、退回修改；
- 每条单据可直接打开 A4 预览；
- 身份由 OA 本地 `fa_user_binding` 解析，不信任外部角色头。

底座层级账号：

| 账号 | 密码 | 层级 |
|---|---|---|
| `admin` | `admin123` | 管理员 |
| `worker` | `worker123` | 物业普通员工 |
| `worker2` | `worker2123` | 物业普通员工（同层级第二人） |
| `senior` | `senior123` | 物业高级员工（OA 审批人） |
| `contractor` | `contractor123` | 施工工人 |
| `supervisor` | `supervisor123` | 监理 |
| `user` | `user123` | 租户/用户 |
| `user2` | `user2123` | 租户/用户（同层级第二人） |

### 站内通知

- 通知中心在**底座**：登录后顶栏铃铛显示未读数，支持全部已读、点击跳转业务页面；
- OA 在提交、逐级审批、通过/驳回/退回时写入底座通知；
- 实时推送使用 SSE（`/api/v1/notifications/stream`），断线自动重连，另有 30 秒轮询兜底；
- 外部 Agent 通过内部令牌调用 `POST /api/v1/internal/notifications`，按 `actorId` 投递；
- 配置：底座 `NOTIFY_INTERNAL_TOKEN` 与 OA `BASE_NOTIFY_TOKEN` 保持一致。

### P0 生产化加固

- 签名身份断言：底座 `X-Identity-Assertion`（HMAC-SHA256，120 秒过期），OA 校验；
- 工作台登录：`WORKBENCH_AUTH_ENABLED=true` 时必须用底座账号登录，非 ADMIN 不能切换身份；
- Canonical 任务落库：`fa_canonical_task`，重启后可查询/确认；
- Outbox 后台消费：通知失败重试 3 次，成功后再标记 `PROCESSED`；
- 限流：`/agent/v1`、`/api/v1/oa` 默认 300 次/分钟/身份；
- 指标：`GET /metrics`（Prometheus 文本）；
- 备份：`bash scripts/backup-db.sh`，只备份 `flow_agent_db`；
- 完整清单与上线门禁见 `docs/10-上线检查清单.md`。

### 附件上传/下载

- 文件本体存 MinIO bucket `flow-agent`，元数据存 `fa_attachment`；
- `POST /api/v1/oa/attachments`（multipart，需内部令牌 + Actor）；
- `GET /api/v1/oa/attachments/{no}/download`：申请人/审批人/管理员可下载；
- A4 预览新增附件区，工作台登录态可下载；
- 扩展名白名单、10MB 上限、文件名清洗、强制 attachment + nosniff；
- 安全 E2E **24/24**；本机压测：健康 549 RPS、任务读取 100 RPS、附件下载 22 RPS。

## 7. 技术栈

- Python 3.12+（推荐 3.13）
- FastAPI + Pydantic v2
- LangGraph（生成层编排）
- SQLAlchemy 2 + Alembic（MySQL 8）
- MySQL `flow_agent_db` / Redis 前缀 `flow_agent:` / MinIO bucket `flow-agent`
- pytest + httpx
- 原生 HTML/JS（仅 P2 需要时）

## 8. 资源边界

- 独立库、独立端口、独立 Redis 前缀、独立 bucket；启动前查 `~/Workspace/RESOURCES.md` + `ss -ltn`，先登记后启动。
- 端口候选 `8810`（服务）、`5184`（Web）；`8800` 已被 geoai、`8900/5183` 已被 oa-agent 占用，不得使用。
- 共享中间件只连不用：不重启、不 prune、不清库。
- 不读写其他同级项目；不访问真实 OA 数据。
- 所有样例数据自造/脱敏，不出现公司名、真实菜单名、真实字段清单。

## 9. 快速开始

```bash
cd flow-agent
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && chmod 600 .env
# 按 .env 填 DATABASE_URL（flow_agent_db）
alembic upgrade head
pytest -q

# 启动 / 停止（默认 127.0.0.1:8810）
bash scripts/start-dev.sh
curl -s http://127.0.0.1:8810/health
curl -s http://127.0.0.1:8810/ready
bash scripts/stop-dev.sh

# 评测：R0 纯模型基线（需要 .env 里的 LLM_API_KEY）
bash scripts/run-eval.sh --dry-run
bash scripts/run-eval.sh --set leave-40 --concurrency 4 --out eval/runs/2026-11-25-r0
bash scripts/run-eval.sh --mode r1 --set leave-40 --concurrency 4 --out eval/runs/2026-11-25-r1
bash scripts/run-eval.sh --mode r2 --set leave-40 --concurrency 4 --out eval/runs/2026-11-25-r2
bash scripts/run-eval.sh --mode r3 --set leave-40 --concurrency 4 --out eval/runs/2026-11-25-r3
bash scripts/run-eval.sh --form matter --mode r3 --set matter-40 --concurrency 4 --out eval/runs/2026-11-25-matter-r3
bash scripts/run-eval.sh --form meeting --mode r3 --set meeting-20 --concurrency 4 --out eval/runs/2026-11-25-meeting-r3
bash scripts/run-eval.sh --form seal --mode r3 --set seal-20 --concurrency 4 --out eval/runs/2026-11-25-seal-r3
bash scripts/run-eval.sh --form purchase --mode r3 --set purchase-20 --concurrency 4 --out eval/runs/2026-11-25-purchase-r3
bash scripts/run-eval.sh --report-only --out eval/runs/2026-11-25-matter-r3

# S7 检索与 Outbox
python3 scripts/run-retrieval-eval.py
bash scripts/run-outbox.sh

# S5 底座接入（需底座 8600 已启动）
python3 scripts/check-base-integration.py
python3 scripts/check-base-routing.py
python3 scripts/check-base-p2-routing.py
python3 scripts/check-base-p3-routing.py
python3 scripts/check-base-integration.py --uninstall
```

S0–S8 + R4 + 预览 + 身份矩阵 + 通知中心 + P0 加固 + 附件已验证：`pytest` 157/157、Alembic 迁移 `flow_agent_db` 到 16 张业务表、`/health` 与 `/ready` 均 UP；请假/公文各 40 条、P2 三域各 20 条、公告/归档各 15 条回放跑完；S3 HTTP 草稿→提交→审批→人工修改 diff；S5 底座安装/确认/查询/取消/重启/故障隔离/卸载；S6 三域自然语言→草稿→确认→审批→待办；S7 检索 hit@3 100%、知识沉淀、Outbox 幂等；S8 七域 + 待办 + 看板，公告/归档自然语言路由 10/10；R4 五域严格准确率 80–100%、误放行 0；A4 预览页与打印可用；层级账号矩阵、`/workbench` 审批与底座身份透传通过；底座站内通知、SSE 实时推送与 OA 节点通知通过；签名断言、工作台登录、任务重启恢复、Outbox 自动重试、限流、指标与备份通过；附件上传/下载、24 项安全 E2E、本机压测通过。底座 `mvn test` 82/82。

内部 OA API（S3，S5 再接 Canonical v1）：

```bash
curl -s http://127.0.0.1:8810/api/v1/oa/drafts -H 'Content-Type: application/json' -d @draft.json
curl -s -X POST http://127.0.0.1:8810/api/v1/oa/drafts/<draftNo>/submit \
  -H 'Content-Type: application/json' -d '{"clientTaskId":"demo-1","confirmed":true}'
curl -s http://127.0.0.1:8810/api/v1/oa/todos?actorId=10010
curl -s -X PATCH http://127.0.0.1:8810/api/v1/oa/drafts/<draftNo> \
  -H 'Content-Type: application/json' -d '{"actorId":"10001","edits":{"reason":"改为家里急事"}}'
```
