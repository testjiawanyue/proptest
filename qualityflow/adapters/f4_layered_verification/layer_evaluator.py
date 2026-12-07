# -*- coding: utf-8 -*-
"""F4 分层结果与证据源覆盖评估。

判定分两根轴：
- 执行轴（``status`` 之外单独计算）：该跑的层跑了没有、该有的证据齐不齐。
- 结论轴（``source_results``）：某个证据源自己覆盖的断言/案例有没有失败。

一条业务断言失败只影响它所属证据源的结论，不再让其他证据源和层级覆盖检查
一起变红。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .f4_common import evidence_types, normalize_evidence_type, validate_evidence_items, worst_status
from .manifest_adapter import expected_layers

# 证据源到可接受证据类型的映射。
# ``permission`` 允许由接口拒绝响应（api）承载：权限行为的主要证据就是 401/403
# 响应和账号矩阵，不能强制每一条权限事实都存在独立的 permission 类型文件。
SOURCE_EVIDENCE_TYPES: dict[str, set[str]] = {
    "ui": {"ui"},
    "api": {"api"},
    "db": {"db"},
    "file": {"file"},
    "permission": {"permission", "api"},
    "concurrency": {"concurrency"},
}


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


def _acceptable_evidence(source: str) -> set[str]:
    """返回某个证据源可以接受的证据类型。"""
    return SOURCE_EVIDENCE_TYPES.get(source, {source})


def _case_source_status(result: dict[str, Any], source: str, available: set[str]) -> str | None:
    """读取案例在某个证据源上的状态。

    优先使用案例自带的 ``source_status`` 分源明细（由汇总脚本按断言来源生成）。
    没有分源明细时退回案例整体状态，但该证据源完全没有对应证据时返回 None，
    避免"没测过"被当成"通过"。
    """
    breakdown = result.get("source_status")
    if isinstance(breakdown, dict) and source in breakdown:
        return _status_of(breakdown.get(source))
    if not (available & _acceptable_evidence(source)):
        return None
    return _status_of(result.get("status"))


def _evaluate_coverage(
    *,
    layers: list[str],
    layer_map: dict[str, dict[str, Any]],
    applicable_cases: list[dict[str, Any]],
    case_map: dict[str, dict[str, Any]],
    run_dir: Path | None,
) -> dict[str, Any]:
    """只评估执行覆盖与证据完备，不看业务断言对错。"""
    issues: list[str] = []
    executed_layers: list[str] = []
    missing_layers: list[str] = []
    business_failed_layers: list[str] = []
    execution_error = False

    for layer in layers:
        item = layer_map.get(layer)
        if not item:
            issues.append(f"缺少层级结果：{layer}")
            missing_layers.append(layer)
            continue
        status = _status_of(item.get("status"))
        if status == "not_run":
            issues.append(f"{layer} 未执行")
            missing_layers.append(layer)
        elif status == "error":
            issues.append(f"{layer} 执行出错")
            execution_error = True
        else:
            executed_layers.append(layer)
            # 业务断言失败不等于没执行，仅作透明度提示，不影响本轴结论。
            if status == "failed":
                business_failed_layers.append(layer)

    executed_cases: list[str] = []
    missing_cases: list[str] = []
    for case in applicable_cases:
        case_id = str(case.get("case_id"))
        result = case_map.get(case_id)
        if not result:
            issues.append(f"缺少案例结果：{case_id}")
            missing_cases.append(case_id)
            continue
        status = _status_of(result.get("status"))
        detail = str(result.get("message") or "").strip()
        if status == "not_run":
            issues.append(f"{case_id} 未执行" + (f"：{detail}" if detail else ""))
            missing_cases.append(case_id)
            continue
        if status == "error":
            issues.append(f"{case_id} 执行出错" + (f"：{detail}" if detail else ""))
            execution_error = True
            continue
        executed_cases.append(case_id)
        available = evidence_types(result.get("evidence", []) or [])
        required = {normalize_evidence_type(item) for item in case.get("required_evidence", []) or []}
        missing = sorted(required - available)
        if missing:
            issues.append(
                f"{case_id} 缺少证据：{', '.join(missing)}（执行状态 {status}" + (f"，{detail}" if detail else "") + "）"
            )
        issues.extend(
            validate_evidence_items(
                result.get("evidence", []) or [],
                run_dir=run_dir,
                label=f"{case_id} 证据",
            )
        )

    if execution_error:
        status = "failed"
    elif issues:
        status = "unconfirmed"
    else:
        status = "passed"

    if status == "passed":
        message = f"要求的 {len(layers)} 个层级与 {len(applicable_cases)} 个案例均已执行且证据完备"
        if business_failed_layers:
            message += f"；{', '.join(business_failed_layers)} 业务断言有失败，业务结论见对应 Oracle"
    else:
        message = "；".join(issues)

    return {
        "status": status,
        "message": message,
        "issues": issues,
        "executed_layers": executed_layers,
        "missing_layers": missing_layers,
        "executed_cases": executed_cases,
        "missing_cases": missing_cases,
        "execution": {
            "status": (
                "executed" if status == "passed"
                else "missing" if len(missing_layers) == len(layers) and layers
                else "partial"
            ),
            "layers": executed_layers,
            "missing_layers": missing_layers,
            "cases": len(executed_cases),
            "missing_cases": missing_cases,
        },
    }


def evaluate_layers(
    document: dict[str, Any] | None,
    *,
    manifest: dict[str, Any],
    test_manifest: dict[str, Any],
    profile: dict[str, Any],
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """评估层级覆盖、案例执行和 UI/API/DB/文件/权限/并发证据源结论。"""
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
            "execution": {"status": "missing", "layers": [], "missing_layers": layers, "cases": 0, "missing_cases": []},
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

    coverage = _evaluate_coverage(
        layers=layers,
        layer_map=layer_map,
        applicable_cases=applicable_cases,
        case_map=case_map,
        run_dir=run_dir,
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
                "execution": {"status": "missing", "sources": [source]},
            }
            continue
        failed: list[str] = []
        incomplete: list[str] = []
        collected: list[Any] = []
        executed: list[str] = []
        for case in relevant:
            case_id = str(case.get("case_id"))
            result = case_map.get(case_id)
            if not result:
                incomplete.append(f"{case_id}:缺少结果")
                continue
            available = evidence_types(result.get("evidence", []) or [])
            source_status = _case_source_status(result, source, available)
            case_status = _status_of(result.get("status"))
            case_message = str(result.get("message") or "").strip()
            case_note = f"（{case_message}）" if case_message else ""
            if source_status is None:
                label = {"not_run": "未执行", "error": "执行出错", "failed": "已失败"}.get(case_status, case_status)
                incomplete.append(f"{case_id} {label}{case_note}，无 {source} 证据")
                continue
            collected.extend(result.get("evidence", []) or [])
            executed.append(case_id)
            if source_status in {"failed", "error"}:
                verb = "出错" if source_status == "error" else "失败"
                failed.append(f"{case_id} {source} 断言{verb}{case_note}")
            elif source_status != "passed":
                incomplete.append(f"{case_id} {source} 断言{source_status}{case_note}")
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
            "execution": {
                "status": "executed" if executed and len(executed) == len(relevant) else "partial" if executed else "missing",
                "sources": [source],
                "cases": executed,
            },
        }

    # 覆盖轴结论与证据源结论分开存放：VER-002 只看覆盖，不看业务对错。
    if issues:
        coverage_status = worst_status([coverage["status"], "unconfirmed"])
        coverage_message = "；".join(issues + coverage["issues"])
    else:
        coverage_status = coverage["status"]
        coverage_message = coverage["message"]
    status = coverage_status
    message = coverage_message
    return {
        "status": status,
        "message": message,
        "expected_layers": layers,
        "case_results": applicable_cases,
        "source_results": source_results,
        "execution": coverage["execution"],
        "coverage": {
            "status": coverage["status"],
            "message": coverage["message"],
            "issues": issues + coverage["issues"],
        },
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
