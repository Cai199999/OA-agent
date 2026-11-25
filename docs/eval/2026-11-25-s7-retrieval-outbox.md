# S7：三路检索、知识沉淀与 Outbox（2026-11-25）

> 目标：把“制度 + 用户上下文 + 历史单据”接进草稿链路，并让审批结果沉淀为可检索经验；
> 事件用 outbox 保证可靠，消费者幂等。

## 三路检索

| 路径 | 权重 | 数据 |
|---|---:|---|
| 制度文档 | 0.2 | `data/knowledge/policies.yaml`，20 条自造制度 |
| 用户/组织上下文 | 0.5 | 项目、部门、岗位、余额、会议室、预算等 |
| 历史单据经验 | 0.3 | `fa_knowledge_card` 经验卡 |

- 索引：字符二元组 + 英文/数字词的轻量 BM25。
- Rerank：加权分 0.7 + 关键词重叠 0.3。
- 回放集：`retrieval-20`（20 条查询，跨五域）。
- 结果：**hit@3 = 100%，MRR = 0.9667**。

## 知识沉淀

- `fa_knowledge_card`：标题、摘要、结果、字段内容、关键词、来源单据、来源事件。
- 触发：最终审批（APPROVED / REJECTED / RETURNED）。
- 卡内容由单据字段、校验结果、审批意见确定性生成，不额外调用 LLM。
- 检索时作为“历史单据经验”路径参与加权。

## Outbox 与幂等

- `fa_outbox_event`：`event_id` 唯一，状态 PENDING/PROCESSED/FAILED，失败重试 3 次。
- 提交写 `request.submitted`；最终审批写 `request.decided`。
- `OutboxWorker` 轮询 PENDING，按 `event_id` 幂等创建知识卡。
- 真实 MySQL 冒烟：
  - 创建 → 提交 → 审批通过；
  - worker 第一次 `processed=1 skipped=1`；
  - worker 第二次 `processed=0`；
  - 知识卡 1 张，事件全部 PROCESSED；
  - 检索“请假 家里有事 审批通过”命中 HISTORY 经验卡。
- 命令：`bash scripts/run-outbox.sh`。

## 接入点

- Canonical 草稿输出新增 `retrieval` 字段（请假/公文/P2 三域）。
- 新增能力 `oa.knowledge.search`：query + formType → 三路检索结果。
- 内部 API：`GET /api/v1/oa/knowledge/search?q=...&formType=LEAVE`。
- 迁移：`6417d379563a`，`flow_agent_db` 新增 outbox 与知识卡表。

## 测试

- `pytest` **124/124**。
- 新增：
  - `tests/test_retrieval.py`：top hit + retrieval-20 hit@3。
  - `tests/test_outbox.py`：审批 → outbox → worker 两次 → 1 张卡；检索命中 HISTORY。

## 诚实边界

- 当前是轻量 BM25 + 规则 Rerank，不是神经 embedding / cross-encoder rerank；接口已按 `VectorStore`/`RetrievalService` 预留可替换点。
- Redis Stream/Kafka 尚未接入；当前 outbox + 本地 worker 已满足单实例可靠消费。多实例时需分布式锁/Stream 消费组。
- 知识卡由确定性模板生成，未做 LLM 提炼；后续可在 S8/飞轮阶段替换。
