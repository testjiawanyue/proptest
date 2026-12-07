# -*- coding: utf-8 -*-
"""F4 缺陷分类与关闭状态校验。"""
from __future__ import annotations

from typing import Any

from .f4_common import BLOCKING_DEFECT_CLASSES, CLOSED_DEFECT_STATUSES, is_expired


ALLOWED_CLASSES = BLOCKING_DEFECT_CLASSES | {
    "environment-issue",
    "test-defect",
    "pending-confirmation",
    "accepted-risk",
}
ALLOWED_STATUSES = CLOSED_DEFECT_STATUSES | {
    "open",
    "in-progress",
    "pending-confirmation",
    "deferred",
}


def evaluate_defects(document: dict[str, Any] | None) -> dict[str, Any]:
    """确认失败均已分类，并阻止未关闭的 P0/P1 问题进入 G4。"""
    if not isinstance(document, dict):
        return {
            "status": "not_run",
            "message": "缺少 defects.json，失败尚未完成分类",
            "normalized": {"version": "1.0", "defects": []},
            "counts": {},
        }
    if document.get("version") not in {"1.0", 1}:
        return {
            "status": "error",
            "message": "defects.json version 非法",
            "normalized": document,
            "counts": {},
        }
    defects = document.get("defects")
    if not isinstance(defects, list):
        return {
            "status": "error",
            "message": "defects 必须是数组",
            "normalized": document,
            "counts": {},
        }
    invalid: list[str] = []
    blocking: list[str] = []
    unresolved: list[str] = []
    normalized: list[dict[str, Any]] = []
    counts = {"total": len(defects), "blocking": 0, "unresolved": 0, "closed": 0}
    for index, item in enumerate(defects):
        if not isinstance(item, dict):
            invalid.append(f"defects[{index}] 不是对象")
            continue
        defect_id = str(item.get("id") or f"DEFECT-{index + 1}")
        severity = str(item.get("severity") or "").upper()
        classification = str(item.get("classification") or item.get("category") or "").strip()
        status = str(item.get("status") or "").strip()
        if severity not in {"P0", "P1", "P2", "P3"}:
            invalid.append(f"{defect_id} severity 非法")
        if classification not in ALLOWED_CLASSES:
            invalid.append(f"{defect_id} classification 非法：{classification}")
        if status not in ALLOWED_STATUSES:
            invalid.append(f"{defect_id} status 非法：{status}")
        closed = status in CLOSED_DEFECT_STATUSES
        if closed:
            counts["closed"] += 1
        else:
            counts["unresolved"] += 1
        if closed and status == "accepted-risk":
            if not item.get("approved_by") or not item.get("expires_at"):
                unresolved.append(f"{defect_id}:accepted-risk 缺少审批人或到期时间")
                closed = False
            elif is_expired(item.get("expires_at")):
                unresolved.append(f"{defect_id}:accepted-risk 已过期")
                closed = False
        high_risk = severity in {"P0", "P1"}
        if high_risk and not closed:
            title = str(item.get("title") or "").strip()
            detail = str(item.get("message") or "").strip()
            suffix = ""
            if title:
                suffix += f"「{title}」"
            if detail:
                suffix += f"（{detail}）"
            if classification in BLOCKING_DEFECT_CLASSES:
                blocking.append(f"{defect_id}:{classification}/{status}{suffix}")
                counts["blocking"] += 1
            else:
                unresolved.append(f"{defect_id}:{classification}/{status}{suffix}")
        normalized.append(
            {
                **item,
                "id": defect_id,
                "severity": severity,
                "classification": classification,
                "status": status,
                "closed": closed,
            }
        )
    if invalid:
        status = "error"
        message = "；".join(invalid)
        outcome = "error"
    elif blocking:
        status = "failed"
        message = f"存在未关闭 P0/P1 产品缺陷：{', '.join(blocking)}"
        outcome = "failed"
    elif unresolved:
        status = "unconfirmed"
        message = f"存在未关闭高风险非产品问题：{', '.join(unresolved)}"
        outcome = "unconfirmed"
    else:
        status = "passed"
        open_count = counts["unresolved"]
        message = (
            f"共 {len(defects)} 条缺陷：{counts['closed']} 条已关闭，{open_count} 条未关闭但无 P0/P1 阻断"
            if open_count
            else f"共 {len(defects)} 条缺陷，全部已关闭、证伪、重复或受控接受"
        )
        outcome = "passed"
    return {
        "status": status,
        "message": message,
        "normalized": {"version": "1.0", "defects": normalized},
        "counts": counts,
        "outcome": outcome,
    }
