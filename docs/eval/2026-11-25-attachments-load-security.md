# 附件下载 + E2E 压测与安全测试（2026-11-25）

> 目标：补齐附件上传/下载，并用 E2E 做一次可复现的压测与安全测试。
> 环境：本机单实例 OA + 共享 MySQL/MinIO，无网络延迟；数字只代表本机基线。

## 1. 附件功能

- 元数据表 `fa_attachment`（迁移 `c4d8e2f6a1b3`）：附件号、草稿/单号、上传人、
  文件名、MIME、大小、SHA256、MinIO objectKey。
- 文件本体：MinIO bucket `flow-agent`，对象键 `attachments/YYYY/MM/{attachmentNo}/{fileName}`。
- API：
  - `POST /api/v1/oa/attachments`：multipart 上传，需 `X-Internal-Token` + `X-Actor-Id`；
  - `GET /api/v1/oa/attachments/{no}/metadata`：元数据；
  - `GET /api/v1/oa/attachments/{no}/download`：下载，强制 `attachment` + `nosniff`；
  - `/workbench/attachments/{no}`：工作台登录态下载，供预览页按钮使用。
- 权限：
  - 上传：申请人/管理员，且单据为 `DRAFT`/`RETURNED`；
  - 下载：上传人、申请人、审批链节点审批人、管理员；
  - 其他人统一 403。
- 安全：
  - 扩展名白名单（pdf/图片/Office/文本/zip）；
  - 单文件 10MB 上限；
  - 文件名清洗，防目录穿越；
  - 不返回 objectKey；
  - 下载强制 octet-stream + `Content-Disposition: attachment` + `nosniff`。
- A4 预览新增“附件”区：文件名、大小、SHA256 前缀、下载按钮。

## 2. 安全测试（E2E）

脚本：`scripts/e2e_attachments_security.py`

```bash
PYTHONPATH=src python3 scripts/e2e_attachments_security.py
```

结果：**PASS=24 / FAIL=0**

覆盖：

| 类别 | 用例 |
|---|---|
| 鉴权 | 缺内部令牌、错误令牌、缺 Actor |
| 越权 | 无关人员下载 403；不能给他人草稿上传 403 |
| 审批人 | 提交后审批链节点可下载 200 |
| 类型 | `.exe`、`.html` 拒绝 400 |
| 大小 | 10MB+1 拒绝 413 |
| 路径穿越 | `../../etc/passwd.pdf` → `passwd.pdf` |
| 信息泄露 | 元数据不含 objectKey；附件号不存在/注入 404 |
| 响应头 | `attachment;`、`nosniff` |

## 3. 压测（E2E）

脚本：`scripts/load_test.py`

```bash
PYTHONPATH=src python3 scripts/load_test.py --concurrency 10 --duration 8
```

结果：

| 场景 | 请求数 | RPS | P50 | P95 | P99 | 错误 | 状态码 |
|---|---:|---:|---:|---:|---:|---:|---|
| 健康检查 | 4390 | 548.75 | 12.65ms | 42.87ms | 133.9ms | 0 | 200×4390 |
| Canonical 任务读取 | 801 | 100.12 | 59.4ms | 316.93ms | 587.58ms | 0 | 200×801 |
| 附件下载 | 111 | 22.2 | 417.71ms | 974.7ms | 1244.36ms | 0 | 200×111 |

解读：

- 健康检查是纯内存路径，**549 RPS / P95 43ms**；
- Canonical 任务读取每次查 MySQL，**100 RPS / P95 317ms**；
- 附件下载每次走 MinIO `get_object` + 流式响应，**22 RPS / P95 975ms**，
  是当前最慢路径；
- 全程 **0 错误、0 429**；下载场景使用了申请人/管理员/审批人多个 Actor，
  未触发 300 次/分钟限流。

## 4. 结论与下一步

- 附件上传/下载可用，对象级权限与常见 Web 安全用例通过；
- 本机单实例基线：读接口 100 RPS，附件下载 22 RPS；
- 下一步优化：
  1. 附件下载改预签名 URL 或本地缓存，降低 MinIO 每请求开销；
  2. MinIO 客户端连接池/长连接；
  3. 大文件分片上传与断点续传；
  4. 病毒扫描（ClamAV）与内容嗅探；
  5. 多实例压测、网络延迟/慢盘、限流命中场景；
  6. 压测数据清理脚本（本轮产生若干草稿/附件）。
