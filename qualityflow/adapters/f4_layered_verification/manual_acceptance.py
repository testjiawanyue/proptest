# -*- coding: utf-8 -*-
"""F4 人工准出、实体打印和残余风险校验。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .f4_common import is_expired, validate_path_reference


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
    """校验业务验收人、质量审批人、实体打印和条件例外。"""
    config = profile.get("manual_acceptance", {}) or {}
    if not isinstance(document, dict):
        return {
            "status": "not_run",
            "message": "缺少人工准出记录，G4 不能自动通过",
            "decision": None,
            "normalized": None,
        }
    issues: list[str] = []
    blocking: list[str] = []
    if document.get("version") not in {"1.0", 1}:
        issues.append("人工准出记录 version 非法")
    if document.get("current_evidence") is not True:
        issues.append("人工准出记录未标记 current_evidence=true")
    expected = {
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
    }
    for key, value in expected.items():
        if document.get(key) != value:
            issues.append(f"人工准出记录 {key} 未绑定当前运行")

    decision = str(document.get("decision") or "").strip()
    if decision not in {"pass", "conditional_pass", "block"}:
        issues.append("人工决策 must be pass、conditional_pass 或 block")
    business_fields = ["accepted_by", "role", "accepted_at", "signature_ref", "evidence_path"]
    quality_fields = ["approved_by", "role", "approved_at", "signature_ref", "evidence_path"]
    missing_business = _missing_fields(document.get("business_acceptance"), business_fields)
    missing_quality = _missing_fields(document.get("quality_approval"), quality_fields)
    if missing_business:
        blocking.append(f"业务验收签字缺失字段：{', '.join(missing_business)}")
    if missing_quality:
        blocking.append(f"质量审批签字缺失字段：{', '.join(missing_quality)}")
    for section_name, section in (
        ("business_acceptance", document.get("business_acceptance")),
        ("quality_approval", document.get("quality_approval")),
    ):
        if isinstance(section, dict) and section.get("evidence_path"):
            blocking.extend(
                validate_path_reference(
                    section.get("evidence_path"),
                    run_dir=run_dir,
                    label=f"{section_name} 签字证据",
                )
            )

    if config.get("physical_print") is True:
        physical = document.get("physical_print")
        required_fields = list(config.get("required_fields", []) or [])
        missing_print = _missing_fields(physical, required_fields)
        if not isinstance(physical, dict):
            blocking.append("缺少实体打印验收记录")
        elif physical.get("required") is False:
            blocking.append("配置要求实体打印验收，记录不得声明 required=false")
        elif physical.get("completed") is not True:
            blocking.append("实体打印尚未完成，不能声称打印验收通过")
        elif missing_print:
            blocking.append(f"实体打印记录缺失字段：{', '.join(missing_print)}")
        elif physical.get("evidence_path"):
            blocking.extend(
                validate_path_reference(
                    physical.get("evidence_path"),
                    run_dir=run_dir,
                    label="实体打印验收证据",
                )
            )

    if decision == "conditional_pass":
        for key in ("exception_id", "expires_at", "rationale"):
            if not document.get(key):
                blocking.append(f"conditional_pass 缺少 {key}")
        if document.get("expires_at") and is_expired(document.get("expires_at")):
            blocking.append("conditional_pass 的 expires_at 无效或已过期")
        risks = document.get("residual_risks")
        if not isinstance(risks, list) or not risks:
            blocking.append("conditional_pass 必须登记残余风险")
        else:
            for index, risk in enumerate(risks):
                missing = _missing_fields(risk, ["id", "risk", "compensating_control", "owner", "expires_at", "approved_by"])
                if missing:
                    blocking.append(f"残余风险 {index + 1} 缺少字段：{', '.join(missing)}")
                elif is_expired(risk.get("expires_at")):
                    blocking.append(f"残余风险 {index + 1} 的 expires_at 无效或已过期")
    if decision == "block":
        issues.append("业务或质量人工裁定为 block")

    if issues:
        status = "failed"
        message = "；".join(issues + blocking)
    elif blocking:
        status = "unconfirmed"
        message = "；".join(blocking)
    else:
        status = "passed"
        message = (
            "业务验收、质量审批和实体打印签字完整"
            if decision == "pass"
            else "条件通过签字、例外编号、到期时间和残余风险完整"
        )
    return {
        "status": status,
        "message": message,
        "decision": decision,
        "normalized": document,
    }
