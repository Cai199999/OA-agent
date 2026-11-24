# flow-agent

**协同办公入口 Agent：请假申请 + 事项/公文要素**

> 非结构化输入 → 结构化单据 → 硬规则校验 → 缺失追问 → 人工确认 → 落库 → 字段级证据 → 回放评测。

当前状态：**文档阶段（2026-11-24）**。本仓库只写设计与规格，代码在文档评审通过后开始。

---

## 1. 这个项目要证明什么

一句话判断：

> OA 与工单是同一类系统的两种形态：非结构化输入 → 结构化表单 → 路由/审批 → 闭环。瓶颈在入口的“人肉翻译”。

本项目只做入口这一段，并且把它做成**可评测、可复盘、可迭代**的工程件：

- 模型只产出候选，规则层有一票否决权；
- 校验失败回退追问，不硬猜；
- 每个字段都有来源证据，人工改动留 diff；
- 同一套引擎跑两类单据，同一套指标并排比较。

## 2. P1 范围

| 域 | 表单 | 状态 |
|---|---|---|
| `ticket-like` | 请假申请表 | P1 |
| `document-like` | 事项/公文要素（文种、标题、主送、抄送、密级、紧急程度、编号） | P1 |
| 会议室预约 | 动态资源约束 | P2 |
| 文档归档元数据 | 文件 → 元数据 | P3 |

明确不做：全自动提交、真实公司数据、复杂条件分支、组织架构同步、对接真实 OA、移动端、通用 RAG 问答。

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

## 4. 底座冻结

- 底座（`wuye-agent`）在 `base-freeze-2026-11-24` 打 tag 冻结。
- 本项目**不修改底座任何 tracked 文件**，只通过公开 HTTP API 接入。
- `flow-agent/` 是独立 Git 仓库，已写入底座 `.git/info/exclude`，不进入底座版本。
- 底座运行态 Agent 持久化由本项目 `scripts/attach-to-base.sh` 补偿（底座代码零改动），限制见 `docs/05-底座接入与冻结.md`。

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
| [`docs/adr/0001-底座冻结与零改动接入.md`](docs/adr/0001-底座冻结与零改动接入.md) | 冻结决策、取舍、后果 |

## 6. 技术栈

- Python 3.12+（推荐 3.13）
- FastAPI + Pydantic v2
- LangGraph（生成层编排）
- SQLAlchemy 2 + Alembic（MySQL 8）
- MySQL `flow_agent_db` / Redis 前缀 `flow_agent:` / MinIO bucket `flow-agent`
- pytest + httpx
- 原生 HTML/JS（仅 P2 需要时）

## 7. 资源边界

- 独立库、独立端口、独立 Redis 前缀、独立 bucket；启动前查 `~/Workspace/RESOURCES.md` + `ss -ltn`，先登记后启动。
- 共享中间件只连不用：不重启、不 prune、不清库。
- 不读写其他同级项目；不访问真实 OA 数据。
- 所有样例数据自造/脱敏，不出现公司名、真实菜单名、真实字段清单。

## 8. 快速开始（待实现）

```bash
cd flow-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && chmod 600 .env
# 待 S0 完成后补充：alembic upgrade head / pytest / uvicorn
```
