# S5 底座接入验证（2026-11-25）

> 底座：`wuye-agent`，tag `base-v1.1-2026-11-24`（未改动）
> 本项目：`flow-agent`，端口 8810，内部令牌鉴权
> 脚本：`scripts/check-base-integration.py`、`scripts/check-base-routing.py`

## 10 项集成清单

| # | 检查 | 结果 |
|---|---|---|
| 1 | H 阶段完成 | ✅ base-v1.1 tag 存在 |
| 2 | 底座回归 | ✅ 101 项 E2E、26 项 smoke 全过（OA 已安装） |
| 3 | 安装 | ✅ 从 Agent Card URL 安装 `oa-entry-agent` |
| 4 | 权限 | ✅ BASE 用户可见并可调用声明能力（H3） |
| 5 | 路由 | ✅ **19/20**（请假 10/10，公文 9/10） |
| 6 | 确认 | ✅ 未确认不落库；确认后生成 `LV-...` 单号 |
| 7 | 证据 | ✅ 已提交单据字段证据 17/17 |
| 8 | 幂等 | ✅ 同 `clientTaskId` 返回同一任务；异体冲突（单测/API） |
| 9 | 故障隔离 | ✅ 停 OA → 底座 `FAILED(DOWNSTREAM_UNAVAILABLE/DEPENDENCY)`，底座 `/health` 200 |
| 10 | 重启 + 卸载 | ✅ 底座重启后 Agent 恢复；卸载后能力与权限消失 |

## 关键链路

1. **安装**：底座管理员拉 Agent Card，健康检查通过，写入 `wa_agent_registry`，H3 写入权限。
2. **自然语言路由**：底座 LLM 看到 `oa.request.draft` / `oa.matter.draft`，请假/公文分别命中。
3. **草稿**：底座工具调用 → 本项目抽取 + R3 归一化 + 规则 → 创建 DRAFT，返回 `draftNo`、字段、校验、追问。
4. **提交确认**：本项目返回 `WAITING_CONFIRM` + 服务端确认令牌；底座存令牌，浏览器不可见。
5. **确认**：底座调用 `/agent/v1/tasks/{taskId}/confirm`；本项目执行提交，返回 `requestNo`、`PENDING_APPROVAL`。
6. **查询/取消**：查询返回单据；取消在待确认阶段取消草稿。
7. **H2**：底座 `/api/v1/profile/forms` 出现 OA 资料段。
8. **H1**：底座重启后 `oa-entry-agent` 自动恢复，无需重装。
9. **故障隔离**：停掉 OA 后底座返回依赖失败，不崩溃、不阻塞其他 Agent。
10. **卸载**：`wa_agent_registry` 标记 REMOVED，H3 权限来源清零，能力从工具目录消失。

## 路由抽查

- 请假 10 条：全部命中 `oa.request.draft`。
- 公文 10 条：9 条命中 `oa.matter.draft`；1 条“写个报告，关于电梯故障”未命中（LLM 路由噪声）。
- 合计 **19/20**，满足 ≥18/20。
- 未命中不影响工具显式调用；记录为底座 LLM 路由的已知噪声（G-05 类）。

## 当前边界

- Canonical 任务状态在进程内保存，OA 重启会丢在途确认任务；底座任务仍在，但确认会失败。生产化需落 Redis/MySQL。
- `oa.matter.draft` 目前只做公文草稿（抽取+规则），公文的持久化/提交/审批留给 S6。
- `oa.profile.bind` 为低风险绑定，暂不要求二次确认；Card 中 `requiresConfirmation=false`。
- 确认令牌只在底座服务端；浏览器只拿 `taskNo`。
- 底座未改动：接入期间只调用公开 HTTP API。

## 复现

```bash
# 1) 启动 flow-agent 与底座（8600，LLM 开启）
bash scripts/start-dev.sh
DEMO_AI=1 bash ../scripts/start-demo.sh

# 2) 安装 + 主链路
python3 scripts/check-base-integration.py

# 3) 20 条自然语言路由
python3 scripts/check-base-routing.py

# 4) 底座回归
python3 ../scripts/e2e_full.py
bash ../scripts/smoke-demo.sh

# 5) 卸载
python3 scripts/check-base-integration.py --uninstall
```
