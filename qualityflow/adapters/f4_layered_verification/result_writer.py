# -*- coding: utf-8 -*-
"""F4 结果归一化和验证报告生成。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from adapters.f2_pr_selfcheck.common import now_iso, read_json, write_json, write_text
from .f4_common import (
    artifact_evidence,
    is_expired,
    sanitize_account_matrix,
    validate_evidence_items,
    validate_path_reference,
)


def _gate_check_map(gate: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """读取门禁检查定义。"""
    return {str(item.get("id")): item for item in gate.get("checks", []) or [] if isinstance(item, dict)}


def _make_check(
    definition: dict[str, Any],
    *,
    status: str,
    message: str,
    evidence: list[dict[str, Any]],
    timestamp: str,
) -> dict[str, Any]:
    """构造与阶段结果 Schema 兼容的检查对象。"""
    return {
        "id": definition["id"],
        "title": definition["title"],
        "status": status,
        "severity": definition["severity"],
        "required": bool(definition["required"]),
        "source": definition["source"],
        "executed_at": timestamp,
        "message": message or f"检查状态：{status}",
        "evidence": evidence,
        "selected_attempt": "current",
    }


def _result_outcome(
    *,
    upstream_passed: bool,
    statuses: list[str],
    manual_decision: str | None,
) -> str:
    """按失败关闭原则计算最终 G4 结论。"""
    if not upstream_passed:
        return "not_run"
    if "error" in statuses:
        return "error"
    if "failed" in statuses or "unconfirmed" in statuses or "skipped" in statuses:
        return "block"
    if "not_run" in statuses:
        return "not_run"
    if manual_decision == "pass":
        return "pass"
    if manual_decision == "conditional_pass":
        return "conditional_pass"
    return "block"


def _render_result_markdown(result: dict[str, Any], checks: list[dict[str, Any]], preflight: dict[str, Any]) -> str:
    """渲染 F4 简短机器摘要。"""
    lines = [
        "# F4 分层验证与系统准出结果",
        "",
        f"> 变更号：`{result.get('change_id')}`  ",
        f"> 运行号：`{result.get('run_id')}`  ",
        f"> 门禁：`G4`  ",
        f"> 结论：`{result.get('outcome')}`",
        "",
        "## 检查结果",
        "",
        "| 检查 | 结论 | 说明 |",
        "|---|---|---|",
    ]
    for item in checks:
        lines.append(f"| {item['id']} {item['title']} | {item['status']} | {item['message']} |")
    lines.extend(["", "## 前置检查", "", "| 检查 | 结论 | 说明 |", "|---|---|---|"])
    for item in preflight.get("checks", []) or []:
        lines.append(f"| {item.get('id')} | {item.get('status')} | {item.get('message')} |")
    lines.extend(
        [
            "",
            "## 失败关闭规则",
            "",
            "- G3 未通过时 F4 为 `not_run`，不得越过独立评审。",
            "- 环境、账号、只读数据库、模板完整性或证据不完整时为 `block`，不得写 `pass`。",
            "- 未关闭 P0/P1 缺陷、缺少业务验收或质量审批时不得写 `pass`。",
            "",
        ]
    )
    return "\n".join(lines)


def _render_verification_report(
    *,
    result: dict[str, Any],
    checks: list[dict[str, Any]],
    preflight: dict[str, Any],
    layers_eval: dict[str, Any],
    oracle_eval: dict[str, Any],
    defects_eval: dict[str, Any],
    manual_eval: dict[str, Any],
) -> str:
    """生成面向人工审阅的验证报告。"""
    lines = [
        "# 订单管理 F4 分层验证报告",
        "",
        f"> 结论：`{result.get('outcome')}`  ",
        f"> 提交：`{result.get('commit')}`  ",
        f"> 环境指纹：`{result.get('environment_fingerprint')}`  ",
        f"> 工作树：`{(result.get('working_tree') or {}).get('status')}`  ",
        f"> 风险等级：`{result.get('risk_level', '')}`",
        "",
        "## 1. 分层验证矩阵",
        "",
        "| 层级 | 状态 | 说明 |",
        "|---|---|---|",
    ]
    for item in layers_eval.get("normalized", {}).get("layers", []) or []:
        lines.append(f"| {item.get('layer')} | {item.get('status')} | {item.get('message', '')} |")
    if not layers_eval.get("normalized", {}).get("layers"):
        for layer in layers_eval.get("expected_layers", []) or []:
            lines.append(f"| {layer} | not_run | 未提供层级执行结果 |")
    lines.extend(["", "## 2. 业务事实证据", "", "| 证据源 | 状态 | 说明 |", "|---|---|---|"])
    for check_id, item in (layers_eval.get("source_results") or {}).items():
        lines.append(f"| {check_id} | {item.get('status')} | {item.get('message')} |")
    lines.extend(["", "## 3. 业务 Oracle", "", "| Oracle | 优先级 | 状态 | 说明 |", "|---|---|---|---|"])
    for item in oracle_eval.get("normalized", {}).get("oracle_results", []) or []:
        lines.append(f"| {item.get('oracle_id')} | {item.get('priority')} | {item.get('status')} | {item.get('message')} |")
    lines.extend(["", "## 4. 缺陷与失败分类", "", defects_eval.get("message", "未分类"), ""])
    lines.extend(["", "## 5. 人工准出", "", manual_eval.get("message", "未提供"), ""])
    lines.extend(["", "## 6. G4 检查结论", "", "| 检查 | 结论 | 说明 |", "|---|---|---|"])
    for item in checks:
        lines.append(f"| {item['id']} {item['title']} | {item['status']} | {item['message']} |")
    lines.extend(["", "## 7. 前置检查", "", "| 检查 | 结论 | 说明 |", "|---|---|---|"])
    for item in preflight.get("checks", []) or []:
        lines.append(f"| {item.get('id')} | {item.get('status')} | {item.get('message')} |")
    lines.extend(
        [
            "",
            "## 8. 证据边界",
            "",
            "- 本报告只接受绑定当前 run_id、change_id、commit 和环境指纹的证据。",
            "- `systemquality` 历史 Oracle、V5 Excel 和旧运行报告不能替代当前执行结果。",
            "- 模板只是 `test-manifest.json` 中登记的执行目录，未执行案例不会被计为通过。",
            "- 实体打印必须有人工签字、设备、时间、文档版本和证据路径；只有 PDF 或 spool 文件不算打印验收。",
            "",
        ]
    )
    return "\n".join(lines)


def write_f4_result(
    *,
    run_dir: Path,
    manifest: dict[str, Any],
    gate: dict[str, Any],
    profile: dict[str, Any],
    test_manifest: dict[str, Any],
    preflight: dict[str, Any],
    layers_eval: dict[str, Any],
    oracle_eval: dict[str, Any],
    defects_eval: dict[str, Any],
    manual_eval: dict[str, Any],
    environment_document: dict[str, Any] | None,
    account_document: dict[str, Any] | None,
    input_provenance: list[dict[str, Any]],
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """写出 F4 的全部机器产物、报告和 14 项门禁结果。"""
    timestamp = now_iso()
    stage_dir = output_dir or (run_dir / "stages" / "f4-layered-verification")
    stage_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = stage_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    environment_path = stage_dir / "environment-snapshot.json"
    accounts_path = stage_dir / "account-matrix-summary.json"
    layers_path = stage_dir / "layers.json"
    oracle_path = stage_dir / "oracle-results.json"
    defects_path = stage_dir / "defects.json"
    manual_path = stage_dir / "manual-acceptance.json"
    preflight_path = stage_dir / "preflight.json"
    inputs_path = raw_dir / "inputs.json"
    write_json(environment_path, environment_document or {"version": "1.0", "current": False, "missing": True})
    write_json(accounts_path, sanitize_account_matrix(account_document))
    write_json(layers_path, layers_eval.get("normalized") or {"version": "1.0", "current_evidence": False, "layers": [], "case_results": []})
    write_json(oracle_path, oracle_eval.get("normalized") or {"version": "1.0", "current_evidence": False, "oracle_results": []})
    write_json(defects_path, defects_eval.get("normalized") or {"version": "1.0", "defects": []})
    write_json(manual_path, manual_eval.get("normalized") or {"version": "1.0", "current_evidence": False, "missing": True})
    write_json(preflight_path, preflight)
    write_json(inputs_path, {"generated_at": timestamp, "inputs": input_provenance})

    preflight_evidence = [
        artifact_evidence(environment_path, run_dir=run_dir, evidence_type="environment", description="当前环境快照"),
        artifact_evidence(accounts_path, run_dir=run_dir, evidence_type="permission", description="账号矩阵脱敏摘要"),
        artifact_evidence(preflight_path, run_dir=run_dir, evidence_type="preflight", description="F4 前置检查"),
        artifact_evidence(inputs_path, run_dir=run_dir, evidence_type="provenance", description="原始输入来源和摘要"),
    ]
    layers_evidence = [artifact_evidence(layers_path, run_dir=run_dir, evidence_type="layers", description="分层验证结果")]
    oracle_evidence = [artifact_evidence(oracle_path, run_dir=run_dir, evidence_type="oracle", description="业务 Oracle 结果")]
    defects_evidence = [artifact_evidence(defects_path, run_dir=run_dir, evidence_type="defects", description="缺陷分类")]
    manual_evidence = [artifact_evidence(manual_path, run_dir=run_dir, evidence_type="manual", description="人工准出记录")]

    definitions = _gate_check_map(gate)
    checks: list[dict[str, Any]] = []
    upstream = next((item for item in preflight.get("checks", []) if item.get("id") == "UPSTREAM-G3"), {})
    upstream_passed = upstream.get("status") == "passed"
    status_by_id: dict[str, tuple[str, str, list[dict[str, Any]]]] = {
        "VER-001": (str(preflight.get("status") or "unconfirmed"), str(preflight.get("message") or ""), preflight_evidence),
        "VER-002": (str(layers_eval.get("status") or "not_run"), str(layers_eval.get("message") or ""), layers_evidence),
        "VER-009": (str(defects_eval.get("status") or "not_run"), str(defects_eval.get("message") or ""), defects_evidence),
        "VER-010": (str(manual_eval.get("status") or "not_run"), str(manual_eval.get("message") or ""), manual_evidence),
    }
    for check_id, item in (layers_eval.get("source_results") or {}).items():
        status_by_id[check_id] = (str(item.get("status") or "unconfirmed"), str(item.get("message") or ""), layers_evidence)
    for oracle_id, item in (oracle_eval.get("checks") or {}).items():
        status_by_id[oracle_id] = (str(item.get("status") or "unconfirmed"), str(item.get("message") or ""), oracle_evidence)

    for check_id, definition in definitions.items():
        if not upstream_passed:
            status, message, evidence = "not_run", "G3 未通过，F4 不得越过独立评审", preflight_evidence
        else:
            status, message, evidence = status_by_id.get(check_id, ("not_run", "该检查没有对应的执行结果", layers_evidence))
        check = _make_check(definition, status=status, message=message, evidence=evidence, timestamp=timestamp)
        source_result = (layers_eval.get("source_results") or {}).get(check_id) or {}
        if source_result.get("applicable") is False:
            check["required"] = False
            check["status"] = "skipped"
            check["message"] = str(source_result.get("message") or message)
        checks.append(check)

    statuses = [item["status"] for item in checks if item.get("required") or item["status"] != "skipped"]
    outcome = _result_outcome(upstream_passed=upstream_passed, statuses=statuses, manual_decision=manual_eval.get("decision"))
    summary = {key: sum(1 for item in checks if item["status"] == key) for key in ("passed", "failed", "error", "unconfirmed", "not_run", "skipped")}
    summary["total"] = len(checks)
    normalized_manual = manual_eval.get("normalized") if isinstance(manual_eval.get("normalized"), dict) else {}
    quality = normalized_manual.get("quality_approval") if isinstance(normalized_manual.get("quality_approval"), dict) else {}
    result = {
        "schema_version": "1.0",
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "flow_id": "F4",
        "gate_id": "G4",
        "module": manifest.get("module"),
        "commit": manifest.get("commit"),
        "working_tree": {
            "status": (manifest.get("working_tree") or {}).get("status"),
            "diff_hash": (manifest.get("working_tree") or {}).get("diff_hash"),
        },
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
        "started_at": timestamp,
        "finished_at": timestamp,
        "outcome": outcome,
        "checks": checks,
        "evidence": preflight_evidence + layers_evidence + oracle_evidence + defects_evidence + manual_evidence,
        "summary": summary,
        "decision": {
            "outcome": outcome,
            "reason": f"F4 自动判定为 {outcome}；前置状态 {preflight.get('status')}",
            "decided_by": quality.get("approved_by") or "F4自动门禁",
            "decided_at": timestamp,
            "expires_at": normalized_manual.get("expires_at"),
            "exception_id": normalized_manual.get("exception_id"),
        },
        "risk_level": manifest.get("risk_level"),
        "test_manifest": test_manifest.get("id"),
        "source_refs": input_provenance,
    }
    write_text(stage_dir / "result.md", _render_result_markdown(result, checks, preflight))
    write_text(
        stage_dir / "verification-report.md",
        _render_verification_report(
            result=result,
            checks=checks,
            preflight=preflight,
            layers_eval=layers_eval,
            oracle_eval=oracle_eval,
            defects_eval=defects_eval,
            manual_eval=manual_eval,
        ),
    )
    write_json(stage_dir / "result.json", result)
    return result


def validate_f4_artifacts(
    *,
    run_dir: Path,
    stage_dir: Path,
    manifest: dict[str, Any],
    required_oracle_ids: list[str],
) -> list[str]:
    """校验 F4 主产物内容和交叉一致性。"""
    errors: list[str] = []
    required = (
        "result.json",
        "result.md",
        "preflight.json",
        "environment-snapshot.json",
        "account-matrix-summary.json",
        "layers.json",
        "oracle-results.json",
        "defects.json",
        "verification-report.md",
        "manual-acceptance.json",
        "raw/inputs.json",
    )
    for name in required:
        if not (stage_dir / name).exists():
            errors.append(f"F4 缺少产物：{name}")
    if errors:
        return errors
    try:
        result_document = read_json(stage_dir / "result.json")
        layers = read_json(stage_dir / "layers.json")
        oracle = read_json(stage_dir / "oracle-results.json")
        defects = read_json(stage_dir / "defects.json")
        manual = read_json(stage_dir / "manual-acceptance.json")
    except Exception as exc:
        return [f"F4 产物无法读取：{exc}"]
    expected_identity = {
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
    }
    for key, value in expected_identity.items():
        if result_document.get(key) != value:
            errors.append(f"F4 result.json 的 {key} 与当前运行不一致")
    if result_document.get("flow_id") != "F4" or result_document.get("gate_id") != "G4":
        errors.append("F4 result.json 的 flow_id/gate_id 必须为 F4/G4")
    outcome = str(result_document.get("outcome") or "")
    if outcome not in {"pass", "conditional_pass", "block", "waive", "pending", "not_run", "error"}:
        errors.append(f"F4 result.json outcome 非法：{outcome or '<empty>'}")
    if outcome not in {"pass", "conditional_pass"}:
        return errors

    for name, document in (("layers.json", layers), ("oracle-results.json", oracle), ("manual-acceptance.json", manual)):
        if document.get("current_evidence") is not True:
            errors.append(f"F4 {name} 未标记 current_evidence=true")
        for key, value in expected_identity.items():
            if document.get(key) != value:
                errors.append(f"F4 {name} 的 {key} 与当前运行不一致")
    for case in layers.get("case_results", []) or []:
        if isinstance(case, dict):
            errors.extend(
                validate_evidence_items(
                    case.get("evidence", []) or [],
                    run_dir=run_dir,
                    label=f"F4 layers.json {case.get('case_id')}",
                )
            )
    oracle_map = {str(item.get("oracle_id")): item for item in oracle.get("oracle_results", []) or [] if isinstance(item, dict)}
    for oracle_id in required_oracle_ids:
        item = oracle_map.get(oracle_id)
        if not item:
            errors.append(f"F4 缺少必需 Oracle 结果：{oracle_id}")
        elif item.get("status") != "passed":
            errors.append(f"F4 必需 Oracle 未通过：{oracle_id}={item.get('status')}")
        elif not item.get("assertions"):
            errors.append(f"F4 Oracle {oracle_id} 没有断言证据")
        else:
            errors.extend(
                validate_evidence_items(
                    item.get("evidence", []) or [],
                    run_dir=run_dir,
                    label=f"F4 Oracle {oracle_id}",
                )
            )
            for assertion in item.get("assertions", []) or []:
                if isinstance(assertion, dict) and assertion.get("evidence_ref"):
                    errors.extend(
                        validate_path_reference(
                            assertion.get("evidence_ref"),
                            run_dir=run_dir,
                            label=f"F4 Oracle {oracle_id} 断言 {assertion.get('assertion_id')}",
                        )
                    )
    for item in defects.get("defects", []) or []:
        severity = str(item.get("severity") or "").upper()
        status = str(item.get("status") or "")
        if severity in {"P0", "P1"} and status not in {"resolved", "false-positive", "duplicate"}:
            controlled_acceptance = (
                status == "accepted-risk"
                and bool(item.get("approved_by"))
                and bool(item.get("expires_at"))
                and not is_expired(item.get("expires_at"))
            )
            if not controlled_acceptance:
                errors.append(f"F4 存在未关闭高风险缺陷：{item.get('id')}")
    if manual.get("decision") not in {"pass", "conditional_pass"}:
        errors.append("F4 人工准出决策不是 pass 或 conditional_pass")
    for section in ("business_acceptance", "quality_approval"):
        if not isinstance(manual.get(section), dict):
            errors.append(f"F4 人工准出缺少 {section}")
        elif manual.get(section, {}).get("evidence_path"):
            errors.extend(
                validate_path_reference(
                    manual.get(section, {}).get("evidence_path"),
                    run_dir=run_dir,
                    label=f"F4 人工准出 {section}",
                )
            )
    physical = manual.get("physical_print")
    if isinstance(physical, dict) and physical.get("evidence_path"):
        errors.extend(
            validate_path_reference(
                physical.get("evidence_path"),
                run_dir=run_dir,
                label="F4 实体打印验收",
            )
        )
    if manual.get("decision") == "conditional_pass":
        if not manual.get("exception_id") or not manual.get("expires_at"):
            errors.append("F4 条件通过缺少 exception_id 或 expires_at")
        elif is_expired(manual.get("expires_at")):
            errors.append("F4 条件通过的 expires_at 无效或已过期")
    return errors
