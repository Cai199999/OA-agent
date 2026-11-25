# S6c：P2 三域底座路由与回归（2026-11-25）

> 目标：验证会议室/用印/采购能在底座里被自然语言路由，且不影响原有 Agent。
> 脚本：`scripts/check-base-p2-routing.py`；底座：8600，OA：8810。

## 路由抽查

| 域 | 用例 | 命中 |
|---|---:|---:|
| 会议室 | 5 | 5 |
| 用印 | 5 | 5 |
| 采购/维修 | 5 | 5 |
| **合计** | **15** | **15/15** |

示例：

- “明天上午 10 点到 11 点，3 号楼会议室，5 个人，要投影” → `oa.meeting.draft`
- “合同章，采购合同，三份，签署，合同编号 HT-002” → `oa.seal.draft`
- “维修电梯主板，预算 8000，供应商乙公司，MAINT 预算，两家比价” → `oa.purchase.draft`

## 底座回归

| 检查 | 结果 |
|---|---|
| 26 项 smoke | ✅ PASS=26 FAIL=0 |
| 101 项 E2E | ✅ PASS=101 FAIL=0 |
| 管理看板 | ✅ `byAgent` 出现 `oa-entry-agent`（83 单，含测试） |
| 安装/卸载 | ✅ 安装成功；卸载后能力消失 |
| H1/H2/H3 | ✅ 重启恢复、个人中心段、BASE 可见 |

## 演示命令

```bash
# 启动
bash scripts/start-dev.sh
DEMO_AI=1 bash ../scripts/start-demo.sh

# 安装 + 主链路
python3 scripts/check-base-integration.py

# P2 自然语言路由
python3 scripts/check-base-p2-routing.py

# 底座回归
bash ../scripts/smoke-demo.sh
python3 ../scripts/e2e_full.py

# 卸载
python3 scripts/check-base-integration.py --uninstall
```

## 结论

- P2 三域不仅能结构化调用，也能从底座自然语言入口命中。
- 15/15 路由命中，底座 101 E2E + 26 smoke 无回归。
- 看板按 Agent 统计，OA 任务会自动进入 `byAgent`，不需要额外埋点。
- 剩余：用印 1 条负例偏差、P2 专用演示脚本与看板口径，可在 R4/S7 前补。
