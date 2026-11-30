# -*- coding: utf-8 -*-
"""F4 分层结果与证据源覆盖评估。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .f4_common import evidence_types, normalize_evidence_type, validate_evidence_items, worst_status
from .manifest_adapter import expected_layers


def _status_of(value: Any) -> str:
    """把外部执行状态映射到门禁状态。"""
    status = str(value or "").strip().lower()
    aliases = {
        "pass": "passed",
        "ok": "passed",
        "success": "passed",
        "fail": "failed",
        "failure": "failed",
        "blocked": "unconfirmed",
        "block": "unconfirmed",
        "missing": "not_run",
    }
    status = aliases.get(status, status)
    return status if status in {"passed", "failed", "error", "unconfirmed", "not_run", "skipped"} else "unconfirmed"


def _case_map(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """把案例结果转换为字典。"""
    result: dict[str, dict[str, Any]] = {}
    for item in document.get("case_results", []) or []:
        if isinstance(item, dict) and item.get("case_id"):
            result[str(item["case_id"])] = item
    return result


def _layer_map(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """把层级结果转换为字典。"""
    result: dict[str, dict[str, Any]] = {}
    for item in document.get("layers", []) or []:
        if isinstance(item, dict) and item.get("layer"):
            result[str(item["layer"])] = item
    return result


def evaluate_layers(
    document: dict[str, Any] | None,
    *,
    manifest: dict[str, Any],
    test_manifest: dict[str, Any],
    profile: dict[str, Any],
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """评估层级覆盖、案例结果和 UI/API/DB/文件/权限/并发证据源。"""
    layers = expected_layers(profile, str(manifest.get("risk_level") or ""))
    source_checks = {str(key): str(value) for key, value in (profile.get("source_checks", {}) or {}).items()}
    empty_sources = {
        check_id: {"status": "not_run", "message": f"{source} 证据尚未执行", "evidence": []}
        for check_id, source in source_checks.items()
    }
    if not isinstance(document, dict):
        return {
            "status": "not_run",
            "message": "缺少 layers.json，未执行任何分层验证",
            "expected_layers": layers,
            "case_results": [],
            "source_results": empty_sources,
            "normalized": {
                "version": "1.0",
                "current_evidence": False,
                "layers": [],
                "case_results": [],
            },
        }

    issues: list[str] = []
    current_evidence = document.get("current_evidence") is True
    if not current_evidence:
        issues.append("layers.json 未标记 current_evidence=true")
    for key, expected in (
        ("run_id", manifest.get("run_id")),
        ("change_id", manifest.get("change_id")),
        ("commit", manifest.get("commit")),
        ("environment_fingerprint", (manifest.get("environment") or {}).get("fingerprint")),
    ):
        if document.get(key) != expected:
            issues.append(f"layers.json {key} 未绑定当前运行")
    if document.get("historical_evidence_used") is True:
        issues.append("layers.json 将历史证据标记为当前证据")

    layer_map = _layer_map(document)
    case_map = _case_map(document)
    cases = [item for item in test_manifest.get("cases", []) if isinstance(item, dict) and item.get("enabled", True) is not False]
    applicable_cases = [item for item in cases if str(item.get("layer")) in layers]
    coverage_issues: list[str] = []
    for layer in layers:
        item = layer_map.get(layer)
        if not item:
            coverage_issues.append(f"缺少层级结果：{layer}")
            continue
        if _status_of(item.get("status")) != "passed":
            coverage_issues.append(f"{layer} 状态为 {_status_of(item.get('status'))}")

    case_issues: list[str] = []
    for case in applicable_cases:
        case_id = str(case.get("case_id"))
        result = case_map.get(case_id)
        if not result:
            case_issues.append(f"缺少案例结果：{case_id}")
            continue
        if _status_of(result.get("status")) != "passed":
            case_issues.append(f"{case_id} 状态为 {_status_of(result.get('status'))}")
            continue
        available = evidence_types(result.get("evidence", []) or [])
        required = {normalize_evidence_type(item) for item in case.get("required_evidence", []) or []}
        missing = sorted(required - available)
        if missing:
            case_issues.append(f"{case_id} 缺少证据：{', '.join(missing)}")
        case_issues.extend(
            validate_evidence_items(
                result.get("evidence", []) or [],
                run_dir=run_dir,
                label=f"{case_id} 证据",
            )
        )

    source_results: dict[str, dict[str, Any]] = {}
    for check_id, source in source_checks.items():
        relevant = [
            case
            for case in applicable_cases
            if source in {normalize_evidence_type(item) for item in case.get("required_evidence", []) or []}
        ]
        if not relevant:
            source_results[check_id] = {
                "status": "skipped",
                "applicable": False,
                "message": f"当前风险等级没有配置 {source} 证据案例，不适用",
                "evidence": [],
            }
            continue
        failed: list[str] = []
        incomplete: list[str] = []
        collected: list[Any] = []
        for case in relevant:
            case_id = str(case.get("case_id"))
            result = case_map.get(case_id)
            if not result:
                incomplete.append(f"{case_id}:缺少结果")
                continue
            collected.extend(result.get("evidence", []) or [])
            status = _status_of(result.get("status"))
            if status in {"failed", "error"}:
                failed.append(f"{case_id}:{status}")
            elif status != "passed":
                incomplete.append(f"{case_id}:{status}")
                continue
            if source not in evidence_types(result.get("evidence", []) or []):
                incomplete.append(f"{case_id}:缺少{source}证据")
        if failed:
            status = "failed"
        elif incomplete:
            status = "unconfirmed"
        else:
            status = "passed"
        source_results[check_id] = {
            "status": status,
            "applicable": True,
            "message": (
                f"{source} 证据覆盖 {len(relevant)} 个案例并通过"
                if status == "passed"
                else "；".join(failed + incomplete)
            ),
            "evidence": collected,
        }

    overall = worst_status(
        [str(item.get("status")) for item in source_results.values() if item.get("applicable", True)]
    )
    if issues or coverage_issues or case_issues:
        incomplete_status = "failed" if any(item.get("status") == "failed" for item in source_results.values()) else "unconfirmed"
        overall = worst_status([overall, incomplete_status])
    message_parts = issues + coverage_issues + case_issues
    if overall == "passed":
        message = f"风险等级 {manifest.get('risk_level')} 要求的 {len(layers)} 个层级及全部证据源通过"
    else:
        message = "；".join(message_parts) or "层级或证据源未通过"
    return {
        "status": overall,
        "message": message,
        "expected_layers": layers,
        "case_results": applicable_cases,
        "source_results": source_results,
        "normalized": {
            "version": "1.0",
            "current_evidence": current_evidence,
            "run_id": document.get("run_id"),
            "change_id": document.get("change_id"),
            "commit": document.get("commit"),
            "environment_fingerprint": document.get("environment_fingerprint"),
            "generated_at": document.get("generated_at"),
            "layers": document.get("layers", []),
            "case_results": document.get("case_results", []),
        },
    }
