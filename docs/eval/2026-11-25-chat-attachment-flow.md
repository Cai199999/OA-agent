# 对话框附件 → 主 Agent 解析/路由 → 子 Agent 处理（2026-11-25）

> 目标：把“聊天上传合同/材料”做进主 Agent：收文件、通用解析、领域路由、
> 结构化验收；业务判断仍由子 Agent 完成。

## 1. 已实现链路

```text
对话框上传
  → 底座 /api/v1/chat/attachments
  → 本地附件存储 + 元数据（wa_chat_attachment）
  → 主 Agent 通用解析：SIMPLE_TEXT / COMPLEX_MULTIMODAL
  → 领域判定：CONTRACT / OA / UNKNOWN
  → 传 attachmentId + documentText + userIntent 给子 Agent
  → 子 Agent 返回结构化结果
  → 主 Agent 结构化验收：缺信息则回问，否则展示
```

## 2. 主 Agent 能力

### 上传

- `POST /api/v1/chat/attachments`（multipart，JWT）；
- `GET /api/v1/chat/attachments/{no}` 元数据；
- `GET /api/v1/chat/attachments/{no}/download` 仅上传人/管理员；
- 支持：PDF、TXT、MD、CSV、PNG/JPG；
- 大小上限 10MB；文件名清洗；不返回存储路径。

### 解析

| 类型 | 判定 | 处理 |
|---|---|---|
| `SIMPLE_TEXT` | 文本文件；PDF 文本层字符数足够 | 直接抽文本 |
| `COMPLEX_MULTIMODAL` | 图片；扫描 PDF；文本层过少 | 标记需要 OCR/视觉；有文本时先用文本 |
| `FAILED/UNSUPPORTED` | 损坏/不支持 | 提示换文件或转人工 |

PDF 使用 PDFBox 抽取文本层；扫描件/图片的 OCR/视觉适配器尚未接入。

### 路由

输入：用户描述 + 附件文本 + 文件名。

| 领域 | 能力 |
|---|---|
| `CONTRACT` | `contract.review` |
| `OA` | `oa.request.draft` |
| `UNKNOWN` | 回问用户“按 OA 还是合同处理” |

关键词示例：

- 合同：合同、甲方、乙方、违约、付款、验收、保密、服务费、盖章；
- OA：请假、年假、会议室、用印、采购、维修、公告、归档、请示、报告。

### 验收

主 Agent 只做结构化检查：

- OA：`questions` / `missing` / `submittable`；
- 合同：是否有 `overall` / `findings`；
- 不完整：回问缺失信息，不替子 Agent 编结论。

## 3. 子 Agent 入参

```json
{
  "attachmentId": "att_xxx",
  "fileName": "物业服务合同.pdf",
  "documentText": "解析后的正文",
  "pageCount": 8,
  "userIntent": "帮我看看付款和违约条款"
}
```

合同 Mock 已支持 `documentText`：按关键词产出风险项、风险等级、结论、片段。
真实合同 Agent 8400 尚未启动；当前 `.env` 为 `WUYE_AGENT_MODE=http`，
未启动 8400 时合同附件会返回“子 Agent 不可用”。切 `WUYE_AGENT_MODE=mock` 可演示完整闭环。

## 4. 验证

- 底座单测：`mvn test` **88/88**；
- 新增 `ChatAttachmentServiceTest`：文本/PDF/图片、类型拒绝、对象级权限；
- 新增 `ChatAttachmentFlowTest`：上传 → 合同路由 → 审查结果；图片 → NEEDS_VISION；
- Mock 模式手工验证：合同附件路由 `contract.review`，返回 3 个风险点、`overall=FAIL`。

## 5. 边界

- 只支持 PDF 文本层/文本文件；扫描 PDF 与图片需要 OCR/视觉；
- DOCX/Excel 未支持；
- 合同真实 Agent 需启动 8400，或使用 mock；
- 验收循环当前是“一次执行 + 缺信息回问”；合同重试可后续加一次；
- 附件存本地 `data/chat-attachments`，生产应换对象存储 + 病毒扫描；
- 会话/附件尚未接“50 条上下文”策略。
