#!/usr/bin/env python3
"""附件 E2E 安全测试：上传/下载、越权、类型、大小、路径穿越、IDOR。

用法：
  PYTHONPATH=src python3 scripts/e2e_attachments_security.py
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DATASET = ROOT / "eval" / "datasets" / "v1"
BASE = os.getenv("OA_BASE_URL", "http://127.0.0.1:8810").rstrip("/")
TOKEN = os.getenv("OA_INTERNAL_TOKEN", "")

PASS = 0
FAIL = 0


def check(name: str, ok: bool, detail: object = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}  :: {detail}")


def headers(actor: str | None = None, token: str | None = TOKEN) -> dict[str, str]:
    result: dict[str, str] = {}
    if token is not None:
        result["X-Internal-Token"] = token
    if actor:
        result["X-Actor-Id"] = actor
    return result


def main() -> int:
    if not TOKEN:
        print("缺少 OA_INTERNAL_TOKEN")
        return 2
    from flow_agent.domain.leave.schema import LeaveDraft
    from flow_agent.eval.dataset import load_cases

    case = next(
        case for case in load_cases(DATASET, "leave-40") if case.id == "leave-004"
    )
    draft_payload = {
        "actorId": "10002",
        "formType": "LEAVE",
        "draft": LeaveDraft(**case.expected.fields).model_dump(mode="json"),
        "context": case.context.model_dump(mode="json"),
    }

    with httpx.Client(base_url=BASE, timeout=20.0) as client:
        health = client.get("/health")
        check("健康检查", health.status_code == 200, health.text)

        draft = client.post(
            "/api/v1/oa/drafts", json=draft_payload, headers=headers("10002")
        )
        check("创建草稿", draft.status_code == 200, draft.text[:300])
        draft_no = (draft.json().get("data") or {}).get("draftNo")
        if not draft_no:
            return 2

        content = b"%PDF-1.4\nattachment-security-test\n%%EOF"
        upload = client.post(
            "/api/v1/oa/attachments",
            headers=headers("10002"),
            data={"draftNo": draft_no},
            files={"file": ("证明材料.pdf", content, "application/pdf")},
        )
        check("上传 PDF", upload.status_code == 200, upload.text[:300])
        meta = (upload.json().get("data") or {})
        attachment_no = meta.get("attachmentNo")
        check("返回附件号", bool(attachment_no), meta)
        check("元数据不泄露 objectKey", "objectKey" not in meta, meta)
        check("文件名保留中文", meta.get("fileName") == "证明材料.pdf", meta)

        download = client.get(
            f"/api/v1/oa/attachments/{attachment_no}/download",
            headers=headers("10002"),
        )
        check("申请人下载成功", download.status_code == 200, download.status_code)
        check("下载内容一致", download.content == content, download.content[:80])
        check(
            "强制附件下载",
            download.headers.get("content-disposition", "").startswith("attachment;"),
            download.headers.get("content-disposition"),
        )
        check(
            "nosniff",
            download.headers.get("x-content-type-options") == "nosniff",
            download.headers.get("x-content-type-options"),
        )

        unrelated = client.get(
            f"/api/v1/oa/attachments/{attachment_no}/download",
            headers=headers("10004"),
        )
        check("无关人员下载被拒", unrelated.status_code == 403, unrelated.text[:200])

        no_token = client.get(
            f"/api/v1/oa/attachments/{attachment_no}/download",
            headers=headers("10002", token=None),
        )
        check("缺内部令牌被拒", no_token.status_code == 401, no_token.text[:200])

        wrong_token = client.get(
            f"/api/v1/oa/attachments/{attachment_no}/download",
            headers=headers("10002", token="wrong-token"),
        )
        check("错误内部令牌被拒", wrong_token.status_code == 401, wrong_token.text[:200])

        no_actor = client.get(
            f"/api/v1/oa/attachments/{attachment_no}/download",
            headers=headers(),
        )
        check("缺 Actor 被拒", no_actor.status_code == 401, no_actor.text[:200])

        exe = client.post(
            "/api/v1/oa/attachments",
            headers=headers("10002"),
            data={"draftNo": draft_no},
            files={"file": ("evil.exe", b"MZ", "application/octet-stream")},
        )
        check("拒绝 exe", exe.status_code == 400, exe.text[:200])

        html = client.post(
            "/api/v1/oa/attachments",
            headers=headers("10002"),
            data={"draftNo": draft_no},
            files={"file": ("x.html", b"<script>alert(1)</script>", "text/html")},
        )
        check("拒绝 html", html.status_code == 400, html.text[:200])

        oversize = client.post(
            "/api/v1/oa/attachments",
            headers=headers("10002"),
            data={"draftNo": draft_no},
            files={"file": ("big.pdf", b"x" * (10 * 1024 * 1024 + 1), "application/pdf")},
        )
        check("拒绝超大附件", oversize.status_code == 413, oversize.text[:200])

        traversal = client.post(
            "/api/v1/oa/attachments",
            headers=headers("10002"),
            data={"draftNo": draft_no},
            files={"file": ("../../etc/passwd.pdf", content, "application/pdf")},
        )
        check("路径穿越文件名被清洗", traversal.status_code == 200, traversal.text[:200])
        if traversal.status_code == 200:
            check(
                "清洗后仅保留文件名",
                traversal.json()["data"]["fileName"] == "passwd.pdf",
                traversal.json()["data"]["fileName"],
            )

        other_draft = client.post(
            "/api/v1/oa/drafts",
            json={**draft_payload, "actorId": "10004"},
            headers=headers("10004"),
        )
        other_draft_no = (other_draft.json().get("data") or {}).get("draftNo")
        idor = client.post(
            "/api/v1/oa/attachments",
            headers=headers("10002"),
            data={"draftNo": other_draft_no},
            files={"file": ("other.pdf", content, "application/pdf")},
        )
        check("不能给他人草稿上传", idor.status_code == 403, idor.text[:200])

        submitted = client.post(
            f"/api/v1/oa/drafts/{draft_no}/submit",
            headers=headers("10002"),
            json={"clientTaskId": f"att-sec-{uuid.uuid4().hex}", "confirmed": True},
        )
        check("提交草稿", submitted.status_code == 200, submitted.text[:300])
        chain = (submitted.json().get("data") or {}).get("approvalChain") or []
        approver = chain[0].get("actor_id") if chain else None
        if approver:
            approver_download = client.get(
                f"/api/v1/oa/attachments/{attachment_no}/download",
                headers=headers(str(approver)),
            )
            check(
                "审批人可下载",
                approver_download.status_code == 200,
                approver_download.status_code,
            )
        else:
            check("审批链存在", False, chain)

        missing = client.get(
            "/api/v1/oa/attachments/ATT-not-exist/download",
            headers=headers("10002"),
        )
        check("不存在附件返回 404", missing.status_code == 404, missing.text[:200])

        injection = client.get(
            "/api/v1/oa/attachments/%27%20OR%201%3D1/download",
            headers=headers("10002"),
        )
        check("附件号注入无效", injection.status_code == 404, injection.text[:200])

    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
