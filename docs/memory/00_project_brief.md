# 00 项目 Brief

## 项目名称与目标

- **项目**：`flow-agent`（协同办公入口 Agent）
- **一句话**：把自然语言/附件翻译成结构化工单或办公单据，规则层硬校验，缺失就追问，人工确认后落库，全字段留证据，可回放评测。
- **P1 两个域**：请假申请、事项/公文要素。
- **定位**：个人复现项目，用于验证“流程系统入口翻译可由 Agent 承担”的判断；不接入任何真实公司系统，不使用真实数据。

## 核心技术栈

- Python 3.12+（推荐 3.13）+ FastAPI + Pydantic v2
- LangGraph（生成层：分类 → 抽取 → 校验 → 追问 → 草稿）
- 纯 Python 约束层（无 LLM、可单测、一票否决）
- SQLAlchemy 2 + Alembic + MySQL 8（`flow_agent_db`）
- Redis 前缀 `flow_agent:`（幂等/短状态，可选）
- MinIO bucket `flow-agent`（附件，P1 可延后）
- pytest + httpx；回放评测 CLI

## 核心功能模块

1. 入口协议：Agent Card + Canonical v1（供底座安装与调用）
2. 身份与绑定：内部令牌 + Actor + 个人信息绑定 + 本地 RBAC
3. 表单识别与槽位抽取（请假 / 事项公文）
4. 约束层：枚举、必填、日期/工作日、余额、编号、密级、岗位与审批链
5. 缺失字段追问（只问阻塞字段，不硬猜）
6. 草稿回显与人工确认
7. 单据落库 + 字段级证据链 + 人工修改 diff
8. 串行审批流（待办、通过、驳回、退回、抄送）
9. 回放评测：字段准确率、误放行率、追问轮次、修改率、P95、成本
10. 底座接入与运行态恢复（attach 守护，底座零改动）

## 关键判断（写作与答辩口径）

1. OA 与工单是同一类系统的两种形态，不是两个行业。
2. 瓶颈在入口的“人肉翻译”，不在审批引擎。
3. 模型负责理解，规则负责正确；规则层有一票否决权。
4. 缺字段必须追问或交人工，不允许硬猜。
5. 评测不追求绝对高分，追求可解释的增量：基线 → 归因 → 单层修复 → 指标变化。
6. 复现是个人项目：实习给我问题，复现是我自己补的答案。
7. 测试版/脱敏数据不做业务结论，只用于验证配置与流程。
8. 不使用公司真实数据、内部文档原文、真实字段清单；样例全部自造/脱敏。

## 关键约束

- 底座 `wuye-agent` 采用**两阶段**策略：
  1. **H 阶段（解冻）**：做三项与 OA 无关的通用加固——H1 Agent 注册持久化、H2 Manifest 表单聚合、H3 Agent Card 权限声明。
  2. **重新冻结**：H 阶段完成后打 `base-v1.1-2026-11-24`；OA 接入只消费 v1.1，不再改底座。
- 加固是通用能力，不包含 OA 业务；OA 不参与 H 阶段实现。
- 本项目是独立 Git 仓库，位于 `wuye-agent/flow-agent/`，通过底座 `.git/info/exclude` 排除。
- 只通过公开 HTTP API 与底座交互；不共享库、表、代码、进程。
- H1 后动态 Agent 注册持久化到 `wa_agent_registry`，重启自动恢复。
- H2 后个人中心可渲染多个 Agent 的 `forms.personalInfo`；OA 绑定通过 `oa.profile.bind` 完成。
- H3 后 Agent Card 可声明权限，安装时写入并按角色授权；非管理员可用 OA 能力。
- 动态调用仍固定 `X-Actor-Roles: ADMIN`；本项目**忽略该头**，按本地绑定做鉴权（G-02 留作后续通用加固）。
- 独立 MySQL 库 `flow_agent_db`、Redis 前缀 `flow_agent:`、MinIO bucket `flow-agent`。
- 端口需先查 `RESOURCES.md` + `ss -ltn`，先登记后启动；候选 `8810`（OA 服务）、`5184`（Web，若需要）。`8800` 已被 geoai、`8900/5183` 已被 oa-agent 占用，不得使用。
- 共享中间件只连不用：不重启、不 prune、不清库。
- 不读写其他同级项目（含 `agent-gongdan`、`oa-agent`、`ai-property-manager` 等）。

## 当前状态（2026-11-25）

- 文档阶段：README、需求、架构、数据模型、评测、接入、鉴权、路线图、加固方案、ADR 已完成。
- 决策已更新：底座解冻做 H1/H2/H3 通用加固，完成后重新冻结。
- 底座 H1/H2/H3 已在分支 `feat/base-hardening` 实现并提交：
  - H1 `8d97412`：`wa_agent_registry`、启动恢复、令牌 AES-GCM 加密；
  - H2 `e89ff03`：通用 Manifest 表单聚合、`/api/v1/profile/forms`、个人中心分段；
  - H3 `7475e98`：Agent Card `permissions`、安装授权/卸载撤销、审计。
- H4 已完成（2026-11-25）：
  - Flyway v10 → v12 已在共享 `wuye_agent_db` 应用；
  - 安装 → 重启 `restored=1`；卸载 → `REMOVED` → 重启不恢复；
  - 临时 Card 权限写入 3 条，BASE 只见只读能力，ADMIN 见读写；卸载清零，内置 36 条不变；
  - Java 77/77、smoke 26/26、E2E 101/101；
  - 全程 mock，未启动/写入真实物业 8402、合同 8400。
- 已打 annotated tag `base-v1.1-2026-11-24`，底座重新冻结；尚未合并回 `feat/prototype`。
- S0 已完成（2026-11-25）：
  - `docs/09-业务范围与边界.md` + ADR 0003 冻结 P1/P2/P3 范围与不做的清单；
  - 资源已登记：`8810`（服务）、`5184`（Web 预留）、`flow_agent_db`、Redis 前缀 `flow_agent:`、MinIO `flow-agent`；
  - `.venv`（Python 3.13）+ 依赖安装完成；
  - Alembic 初始化并连接 `flow_agent_db`（`alembic_version` 已建）；
  - FastAPI 骨架：`/health`、`/ready`、`/`，`pytest` 4/4；
  - 空评测 CLI：`scripts/run-eval.sh --dry-run` 可用；
  - `ports/event_bus.py` 冻结 EventBus 端口（P2 outbox+Redis Stream，未来 Kafka 适配）。
- 底座未改动；未启动 Kafka/Milvus/Neo4j；未访问真实 OA。
- S1 已完成（2026-11-25）：
  - 请假 Schema：`LeaveDraft`/`LeaveContext`/`WorkCalendar`/`RuleConfig`；
  - 约束层 18 条规则（R-LV-00..17），纯函数、无 IO；
  - `leave-40` 数据集：40 条，20 正例 / 20 负例；
  - 规则单测 24 条；全量 `pytest` 50/50；
  - R0 纯模型基线：字段 98.43%、表单 75.00%、误放行 65.00%、追问 0.20 轮、P95 1497.9ms、29103 token、0 错误；
  - 报告：`docs/eval/2026-11-25-r0.md`；原始运行在 `eval/runs/2026-11-25-r0/`（gitignore）。
- R1/R2 已完成（2026-11-25）：
  - R1 规则门禁：字段 99.74%、表单 80.00%、可提交 100%、误放行 **0%**、追问 0.28；
  - R2 LangGraph：`extract → validate → ask/finalize`；字段 99.22%、表单 92.50%、可提交 100%、误放行 **0%**、平均追问 **0.25 轮**；
  - 新增 R-LV-14..17 来源证据规则：日期/半天/补请/人员附件；
  - 报告：`docs/eval/2026-11-25-r1-r2.md`；原始运行在 `eval/runs/2026-11-25-r1/`、`r2/`。
- R3 已完成（2026-11-25）：
  - 配置/日期归一化：原文天数优先、工作日推结束日期、反向日期归零、补请证据纠正、missing 归一化；
  - 字段 **100%**、表单 **100%**、可提交 **100%**、误放行 **0%**、追问 0.25 轮、P95 1503ms、29033 token；
  - 40 条自造集坏例墙为空；报告 `docs/eval/2026-11-25-r3.md`。
- S3 已完成（2026-11-25）：
  - 10 张表：`fa_request`、`fa_request_field`、`fa_field_evidence`、`fa_validation_result`、
    `fa_workflow_node`、`fa_approval_action`、`fa_audit_log`、`fa_idempotency`、`fa_number_seq`、`fa_llm_usage`；
  - Alembic 迁移 `3db2519c0066` 已在 `flow_agent_db` 应用；
  - 草稿不提交、确认前不进入审批；提交生成编号与审批节点；
  - 串行审批、退回重提、驳回、取消、幂等、审计、字段证据全部覆盖；
  - 内部 API `/api/v1/oa/*`；MySQL 冒烟：草稿→提交→审批通过，证据 17/17；
  - 测试 `pytest` 72/72。

- S4 已完成（2026-11-25）：
  - 公文/事项 Schema、文种/密级/紧急程度/主送/抄送/编号；
  - `matter-40`：40 条，20 正例 / 20 负例；
  - R-DOC-00..10：必填、标题、请示单主送、重复、密级权限、特急原因、编号、公告范围、来源、原文一致；
  - R3：字段 95.56%、文种 100%、误放行 0%、编号单测 100%；
  - 人工修改 diff：`fa_field_edit` + `PATCH /api/v1/oa/drafts/{no}`，追加 HUMAN 证据；
  - 迁移 `556a7f0e7d95`；测试 `pytest` 96/96。

- S5 已完成（2026-11-25）：
  - Agent Card + `/agent/v1/manifest`；Canonical v1 `tasks/get/events/confirm/cancel`；
  - 内部令牌 + `X-Actor-Id`；底座 H1/H2/H3 全部消费成功；
  - 安装 → 草稿 → 提交确认 → 查询 → 取消 → 重启恢复 → 故障隔离 → 卸载全部验证；
  - 底座 101 E2E + 26 smoke 全过；20 条路由 19/20；证据 17/17；
  - 脚本 `check-base-integration.py`、`check-base-routing.py`；报告 `docs/eval/2026-11-25-s5-base-integration.md`；
  - 测试 `pytest` 106/106。

- S6a 已完成（2026-11-25）：
  - 通用表单注册表：LEAVE/MATTER/MEETING/SEAL/PURCHASE；
  - 公文持久化：`oa.matter.draft` 落库，可提交/查询/审批，单号 `GW-`；
  - 会议室 `R-MT-00..08`、用印 `R-SZ-00..05`、采购/维修 `R-CG-00..06`；
  - 三域结构化草稿→提交→审批→待办全部通过；单号 `MT-/SZ-/CG-`；
  - 通用 HTTP `POST /api/v1/oa/drafts` 支持 `formType`；
  - 报告 `docs/eval/2026-11-25-s6-p2-domains.md`。
- S6b 已完成（2026-11-25）：
  - `meeting-20 / seal-20 / purchase-20` 各 20 条，10 正例 / 10 负例；
  - 自然语言抽取 + R3 归一化；
  - R3 指标：会议室 96.88%/100%、用印 98.33%/95%、采购 97.78%/100%，误放行均 0；
  - Canonical 能力 `oa.meeting.draft / oa.seal.draft / oa.purchase.draft`；
  - 报告 `docs/eval/2026-11-25-s6b-p2-extraction.md`；测试 `pytest` 128/128。
- S6c 已完成（2026-11-25）：
  - P2 三域底座自然语言路由 **15/15**；
  - 底座 26 smoke + 101 E2E 无回归；
  - 看板 `byAgent` 自动出现 `oa-entry-agent`；
  - 脚本 `scripts/check-base-p2-routing.py`；报告 `docs/eval/2026-11-25-s6c-p2-base-routing.md`。

- S7 已完成（2026-11-25）：
  - 三路检索：制度 0.2 + 上下文 0.5 + 历史 0.3，轻量 BM25 + Rerank；
  - `retrieval-20` 回放：hit@3 **100%**、MRR 0.9667；
  - 知识沉淀：`fa_knowledge_card`，审批结果自动生成经验卡；
  - Outbox：`fa_outbox_event` + 幂等 worker；重复处理不重复写卡；
  - Canonical `oa.knowledge.search`；草稿输出新增 `retrieval`；
  - 迁移 `6417d379563a`；测试 `pytest` 124/124；
  - 报告 `docs/eval/2026-11-25-s7-retrieval-outbox.md`。
  - 未完成：Redis Stream/Kafka 适配；多实例分布式消费。

- S8 已完成（2026-11-25）：
  - `NOTICE` 公告/通知、`ARCHIVE` 归档元数据，各 15 条数据集；
  - `DIRECTORY` 通讯录、`DASHBOARD` 看板只读；
  - Canonical：`oa.notice.draft / oa.archive.draft / oa.directory.query / oa.dashboard.summary`；
  - 单号 `TZ- / GD-`；7 个单据域 + 待办 + 看板完整；
  - 报告 `docs/eval/2026-11-25-s8-p3-domains.md`；测试 `pytest` 130/130。
- S8b 已完成（2026-11-25）：
  - 公告/归档自然语言抽取 + R3 归一化；
  - 公告 R3 91.85%/100%/误放行 0；归档 R3 93.33%/100%/误放行 0；
  - 底座公告/归档路由 10/10；26 smoke + 101 E2E 无回归；
  - 报告 `docs/eval/2026-11-25-s8b-p3-extraction.md`。

- R4 已完成（2026-11-25）：
  - 缺失集合按规则阻塞字段归一；
  - 指标标点/标题口径归一；
  - P2/P3 归一化：用印文件名称、采购 item、会议室设备、公告 scope/channel、归档扩展名/关键词/保管期；
  - R3 严格准确率：会议室 85%、用印 95%、采购 100%、公告 80%、归档 93.33%；
  - 五域误放行 0；报告 `docs/eval/2026-11-25-r4-strict-accuracy.md`；测试 130/130。

- A4 预览已实现（2026-11-25）：
  - `/preview` 目录（最近单据可点）、标准请假单、标准物业服务合同；
  - `/preview/drafts/{no}`、`/preview/requests/{no}` 动态单据；
  - A4 版式、打印/PDF、规则/审批链/证据/签字栏；
  - Canonical 输出新增 `title`/`summary`/`previewUrl`，底座聊天卡片显示标题与摘要；
  - 底座 UI 读取 `previewUrl` 渲染“预览单据”按钮（仅前端静态资源，提交 `ea9f1e8`，后端契约不变）；
  - 预览页不显示字段证据；
  - 报告 `docs/eval/2026-11-25-preview-ui.md`；测试 133/133。

- 层级账号矩阵已完成（2026-11-25）：
  - `fa_user_binding`（迁移 `9c1a7d2e4b60`）承载 actorId → 工号/部门/项目/岗位/密级/审批人/业务角色；
  - `IdentityService` 幂等补种 13 个层级身份，七个单据域不再硬编码上下文；
  - 底座新增 `senior/contractor/supervisor` 账号，动态 Agent 调用透传真实角色与租户；
  - OA 仍忽略 `X-Actor-Roles`，只用 actorId 查本地绑定，避免底座角色提权；
  - `/workbench` 工作台支持切换身份、待办审批、A4 预览；
  - 验证：worker 发起 → 高级员工 `20002` 审批通过；base senior 聊天生成的 OA 草稿 applicant 为 `20002`；
  - OA `pytest` 137/137，底座 `mvn test` 77/77；
  - 报告 `docs/eval/2026-11-25-identity-matrix.md`。

- 底座站内通知中心已完成（2026-11-25）：
  - 底座新增 `wa_notification`（Flyway V13）与 `/api/v1/notifications`；
  - 内部写入接口 `/api/v1/internal/notifications`（`NOTIFY_INTERNAL_TOKEN`）；
  - 用户侧未读数、单条/全部已读、SSE 实时流 `/api/v1/notifications/stream`；
  - 顶栏铃铛 + 未读角标 + 通知列表；断线重连 + 30 秒轮询兜底；
  - OA 在提交/下一审批节点/通过/驳回/退回时通过 `Notifier` 写入底座；
  - 通知失败不影响单据主流程，底座按 `dedupKey` 去重；
  - 验证：OA `pytest` 139/139，底座 `mvn test` 80/80，真实 HTTP + SSE 通过；
  - 报告 `docs/eval/2026-11-25-notification-center.md`。

- P0 生产化加固已完成（2026-11-25）：
  - 底座 → 子 Agent 签名身份断言 `X-Identity-Assertion`（HMAC-SHA256，120 秒）；
  - `/workbench` 支持底座登录（`WORKBENCH_AUTH_ENABLED=true`），非 ADMIN 不能切换身份；
  - Canonical 任务落 `fa_canonical_task`，重启后仍可查询/确认；
  - Outbox 后台线程自动消费，通知失败重试 3 次；
  - 限流：`/agent/v1`、`/api/v1/oa` 默认 300 次/分钟/身份；
  - `/metrics` Prometheus 文本指标；`scripts/backup-db.sh` 只备份 `flow_agent_db`；
  - 上线清单 `docs/10-上线检查清单.md`；
  - 验证：OA `pytest` 152/152，底座 `mvn test` 82/82；任务跨重启、签名断言、工作台登录、Outbox 自动消费实测通过；
  - 仍未做：多实例 SSE/任务、Redis Stream/Kafka、企业 SSO、组织架构同步、真实 OA 对接、正式压测/安全/UAT。

- 附件与 E2E 压测/安全测试已完成（2026-11-25）：
  - `fa_attachment` + MinIO bucket `flow-agent`；上传/下载/元数据 API；
  - 申请人/审批人/管理员可下载，无关人员 403；扩展名白名单、10MB 上限、文件名清洗、attachment + nosniff；
  - A4 预览新增附件区，工作台登录态可下载；
  - 安全 E2E 24/24（越权、缺/错令牌、exe/html、超大、路径穿越、IDOR、注入）；
  - 本机压测（10 并发）：健康 549 RPS/P95 43ms、任务读取 100 RPS/P95 317ms、附件下载 22 RPS/P95 975ms；
  - 报告 `docs/eval/2026-11-25-attachments-load-security.md`；OA `pytest` 157/157。

- 求职数字故事已整理（2026-11-25）：
  - `docs/11-求职数字故事.md`：10 个核心数字、2 分钟主线、简历 Bullet、8 个追问、证据表；
  - 核心口径：误放行 65% → 0；字段 98.43% → 100%；表单严格 75% → 100%；
  - 7 域 / 170 回放 / 67 规则 / 44-45 路由 / hit@3 100% / OA 152 + 底座 82 测试；
  - 明确“自造回放集满分 ≠ 生产泛化”，不硬吹上线。

## 2026-11-26 OA 1.1.0 任务级 Skills

- Manifest / Agent Card 升级 `1.1.0`，新增 12 个 Skills：
  `oa.leave`、`oa.matter`、`oa.meeting`、`oa.seal`、`oa.purchase`、`oa.notice`、
  `oa.archive`、`oa.workflow`、`oa.profile`、`oa.knowledge`、`oa.directory`、`oa.dashboard`。
- 任务请求新增 `skillId`：
  - 未知 Skill → 404 `SKILL_NOT_FOUND`；
  - `taskType` 不属于 Skill → 400 `SKILL_TASK_MISMATCH`；
  - 不传 `skillId` 的旧调用完全兼容。
- 任务视图返回 `skillId`；`fa_canonical_task.skill_id` 落库（Alembic `d7e9f3a2b6c1`）。
- 主 Agent 侧：OA Card `1.1.0 / 18 能力 / 12 Skill`；
  `oa.request.draft`、`oa.request.submit` 任务均带 `skillId=oa.leave`，
  请假提交确认成功；主平台真实 E2E **101/101**。
- OA pytest：**162/162**。

## 下一步

1. S9：演示脚本、总报告、面试材料。
2. 可选：签名身份断言（HMAC/JWT）、Redis Stream 适配、Milvus/Neo4j 演示。 
