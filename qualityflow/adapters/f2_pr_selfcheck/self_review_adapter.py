# -*- coding: utf-8 -*-
"""阶段3人工PR自审记录校验。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from .common import now_iso, read_json, sha256_file, write_json


def build_self_review_template(required_ids: list[str], *, reviewer: str = "") -> dict[str, Any]:
    """生成人工自审模板。"""
    descriptions = {
        "REQ": "需求编号、变更目标和PR描述可追溯",
        "SCOPE": "变更文件全部在订单模块允许范围内",
        "API": "接口路径、参数、响应和错误码与F1契约一致",
        "AUTH": "鉴权和权限语义与服务端一致",
        "DATA": "事务、并发、版本、状态和幂等设计合理",
        "SECURITY": "无注入、路径穿越、敏感日志和文件下载风险",
        "ERROR": "失败路径状态码、提示和副作用符合预期",
        "ARCH": "未破坏模块边界或引入逆向依赖",
        "TEST_IMPACT": "阶段5测试计划能覆盖本次行为变化",
        "AI_TRIAGE": "Semgrep和Copilot发现已逐条处置",
    }
    return {
        "schema_version": "1.0",
        "reviewer": reviewer,
        "reviewed_at": now_iso(),
        "review_scope": "订单管理阶段3 PR提交前自审",
        "checklist": [
            {"id": item, "result": "failed", "note": descriptions.get(item, "请填写自审结论")}
            for item in required_ids
        ],
        "findings": [],
    }


def validate_self_review(
    *,
    review_file: Path | None,
    required_ids: list[str],
    allow_not_applicable: bool,
    stage_dir: Path,
    run_dir: Path,
) -> dict[str, Any]:
    """校验人工自审文件，并把有效文件复制到阶段目录。"""
    template_path = stage_dir / "self-review.template.json"
    if not review_file or not review_file.exists():
        write_json(template_path, build_self_review_template(required_ids))
        return {
            "status": "failed",
            "message": "未提供人工自审文件；已生成 self-review.template.json",
            "findings": [],
            "evidence": [
                {
                    "type": "self-review-template",
                    "path": str(template_path.relative_to(run_dir)).replace("\\", "/"),
                    "sha256": sha256_file(template_path),
                    "redacted": False,
                    "description": "阶段3人工自审模板",
                }
            ],
        }

    try:
        payload = read_json(review_file)
    except Exception as exc:
        return {"status": "failed", "message": f"人工自审文件无法读取：{exc}", "findings": [], "evidence": []}

    if not isinstance(payload, dict):
        return {
            "status": "failed",
            "message": "人工自审文件顶层必须是对象",
            "findings": ["自审文件顶层必须是对象"],
            "evidence": [],
        }

    findings: list[str] = []
    if payload.get("schema_version") != "1.0":
        findings.append("schema_version必须为1.0")
    if not str(payload.get("reviewer") or "").strip():
        findings.append("reviewer不能为空")
    reviewed_at = str(payload.get("reviewed_at") or "").strip()
    if not reviewed_at:
        findings.append("reviewed_at不能为空")
    else:
        try:
            datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
        except ValueError:
            findings.append("reviewed_at必须是ISO 8601时间")

    checklist = payload.get("checklist") if isinstance(payload, dict) else []
    if not isinstance(checklist, list):
        checklist = []
        findings.append("checklist必须是数组")
    by_id = {str(item.get("id")): item for item in checklist if isinstance(item, dict)}
    for item_id in required_ids:
        item = by_id.get(item_id)
        if not item:
            findings.append(f"缺少自审项：{item_id}")
            continue
        result = str(item.get("result") or "")
        if result == "failed":
            findings.append(f"自审项未通过：{item_id}")
        elif result == "not_applicable" and not allow_not_applicable:
            findings.append(f"自审项不允许不适用：{item_id}")
        elif result not in {"passed", "failed", "not_applicable"}:
            findings.append(f"自审项结果非法：{item_id}={result}")

    raw_findings = payload.get("findings") if isinstance(payload, dict) else []
    if not isinstance(raw_findings, list):
        raw_findings = []
        findings.append("findings必须是数组")
    open_findings = [
        item for item in raw_findings
        if isinstance(item, dict) and str(item.get("status") or "open") not in {"resolved", "false-positive", "accepted-risk"}
    ]
    if open_findings:
        findings.append(f"仍有 {len(open_findings)} 条自审发现未关闭")

    output = stage_dir / "self-review.json"
    write_json(output, payload)
    status = "failed" if findings else "passed"
    return {
        "status": status,
        "message": "人工自审记录完整" if status == "passed" else "；".join(findings),
        "findings": findings,
        "payload": payload,
        "evidence": [
            {
                "type": "self-review",
                "path": str(output.relative_to(run_dir)).replace("\\", "/"),
                "sha256": sha256_file(output),
                "redacted": False,
                "description": "阶段3人工PR自审记录",
            }
        ],
    }