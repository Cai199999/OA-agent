# P0 生产化加固（2026-11-25）

> 目标：把“能演示”推进到“可内测”，补上身份、状态、投递、限流、指标、备份。
> 不代表正式生产；正式上线门禁见 `docs/10-上线检查清单.md`。

## 1. 完成项

| 项 | 实现 | 验证 |
|---|---|---|
| 签名身份断言 | 底座 `IdentityAssertionService` 签 `X-Identity-Assertion`；OA `verify_identity_assertion` 校验签名/受众/过期/actor | 有效 200；篡改 actor 401 |
| 工作台登录 | `WORKBENCH_AUTH_ENABLED=true`；登录底座后 cookie 保存 JWT；非 ADMIN 不能切换 actor | 无 cookie 显示登录页；senior 无切换；admin 可切 30010 |
| Canonical 任务持久化 | `fa_canonical_task` + `SqlCanonicalTaskStore`；`execute/confirm/cancel` 显式回写 | 创建任务 → 重启 OA → 仍可 GET |
| Outbox 自动消费 | lifespan 启动后台线程，5 秒轮询；通知失败抛错重试 3 次 | 事件自动变 `PROCESSED`；失败首轮 `PENDING/attempts=1` |
| 限流 | 进程内滑动窗口，按 `X-Actor-Id`/IP；默认 300 次/分钟 | 单元测试 |
| 指标 | `/metrics` Prometheus 文本：up、uptime、请求总数、4xx/5xx、限流数 | 实际请求可读 |
| 备份 | `scripts/backup-db.sh`，只备份 `flow_agent_db`，保留 7 天 | 脚本门禁拒绝非本项目库 |

## 2. 关键设计

- **身份**：底座签名只证明“这个 actorId 是当前登录用户”，OA 仍查
  `fa_user_binding` 决定业务角色；签名不替代本地授权。
- **持久化**：任务表保存 output/error/confirmation/pending/events，
  确认令牌可按 token 反查；重启后客户端可继续确认。
- **投递**：同步通知保证即时，Outbox 后台线程保证失败重试；
  底座 `dedupKey` 保证两者不重复。
- **限流**：测试环境自动关闭，避免测试互相影响；多实例需改 Redis。
- **工作台**：开发可切换身份；生产以底座登录态为准，ADMIN 才能演示切换。

## 3. 验证

```bash
cd /home/admin1/Workspace/wuye-agent/flow-agent
PYTHONPATH=src .venv/bin/pytest -q          # 152 passed

cd /home/admin1/Workspace/wuye-agent/apps/java-bff
mvn -q test                                  # 82 passed
```

手工链路：

1. `GET /workbench` 无 cookie → 登录页；
2. `senior` 登录 → 只看到 `20002`，无身份下拉；
3. `admin` 登录 → 可切换 `30010` 等岗位层级；
4. 直接调用 OA 带合法断言 → 200；actor 与断言不一致 → 401；
5. 创建 canonical 任务 → 重启 OA → 任务仍可查询；
6. 提交单据后不运行 `run-outbox.sh`，5 秒内事件自动 `PROCESSED`；
7. `GET /metrics` 返回 `flow_agent_up 1`。

## 4. 还未完成（正式上线门禁）

- 企业 SSO / AD / 企业微信；
- 多实例任务、SSE、限流（Redis）；
- Redis Stream/Kafka + 死信队列；
- 组织架构同步、附件 MinIO、真实 OA 对接；
- 压测、安全测试、业务 UAT、统一日志/告警/值班；
- 数据保留期、个人信息影响评估、合规审批。
