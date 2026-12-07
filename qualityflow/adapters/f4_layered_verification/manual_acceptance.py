# -*- coding: utf-8 -*-
"""F4 验证范围与延期项登记校验（纯机器事实，不含人工签字）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any


def _missing_fields(item: Any, fields: list[str]) -> list[str]:
    """返回对象中缺失或为空的字段。"""
    if not isinstance(item, dict):
        return fields
    result: list[str] = []
    for key in fields:
        value = item.get(key)
        if not isinstance(value, str) or not value.strip():
            result.append(key)
    return result


def evaluate_manual_acceptance(
    document: dict[str, Any] | None,
    *,
    manifest: dict[str, Any],
    profile: dict[str, Any],
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """校验验证范围登记是否绑定当前运行、延期验证项是否完整。

    人工签字环节已移除：本函数不再读取业务/质量签字、实体打印验收或人工裁定，
    G4 结论只由测试证据、Oracle 断言和缺陷判定决定。
    """
    if not isinstance(document, dict):
        return {
            "status": "failed",
            "message": "缺少验证范围登记记录",
            "decision": None,
            "normalized": None,
        }
    issues: list[str] = []
    if document.get("version") not in {"1.0", 1}:
        issues.append("验证范围登记 version 非法")
    if document.get("current_evidence") is not True:
        issues.append("验证范围登记未标记 current_evidence=true")
    expected = {
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
    }
    for key, value in expected.items():
        if document.get(key) != value:
            issues.append(f"验证范围登记 {key} 未绑定当前运行")

    deferred = document.get("deferred_validations", [])
    formal_blockers: list[str] = []
    if not isinstance(deferred, list):
        issues.append("deferred_validations 必须是数组")
        deferred = []
    else:
        for index, item in enumerate(deferred):
            if not isinstance(item, dict):
                issues.append(f"延期验证项 {index + 1} 不是对象")
                continue
            missing = _missing_fields(item, ["id", "status", "validate_in"])
            if missing:
                issues.append(f"延期验证项 {index + 1} 缺少字段：{', '.join(missing)}")
                continue
            # 正式准出阻断项不能仅因“已登记延期”就视为通过；豁免和验收都必须有可审计事实。
            closed_statuses = {"verified", "passed", "waived", "accepted-risk", "not-applicable"}
            if item.get("formal_pass_blocking") is True and item["status"] not in closed_statuses:
                formal_blockers.append(str(item["id"]))
            if item["status"] == "waived":
                waiver_missing = _missing_fields(item, ["approved_by", "approved_at", "rationale"])
                if waiver_missing:
                    issues.append(f"延期验证项 {item['id']} 豁免缺少字段：{', '.join(waiver_missing)}")
            if item["status"] in {"verified", "passed"}:
                verification_missing = _missing_fields(item, ["verified_by", "verified_at", "evidence_path"])
                if verification_missing:
                    issues.append(f"延期验证项 {item['id']} 验收缺少字段：{', '.join(verification_missing)}")

    if issues:
        status = "failed"
        message = "验证范围登记不完整：" + "；".join(issues)
    elif formal_blockers:
        status = "unconfirmed"
        message = f"正式准出阻断项尚未关闭：{', '.join(formal_blockers)}"
    else:
        status = "passed"
        message = f"测试证据与延期验证项登记完整（{len(deferred)} 项）；人工签字环节已移除"
    return {
        "status": status,
        "message": message,
        "decision": None,
        "normalized": document,
    }
