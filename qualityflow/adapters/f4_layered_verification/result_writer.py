# -*- coding: utf-8 -*-
"""F4 结果归一化和验证报告生成。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from adapters.f2_pr_selfcheck.common import now_iso, read_json, write_json, write_text
from adapters.gate_exceptions import redline_ids, resolve_outcome
from .f4_common import (
    artifact_evidence,
    is_expired,
    sanitize_account_matrix,
    validate_evidence_items,
    validate_path_reference,
)


GENERIC_CHECK_PREFIX = "VER-"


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
    execution: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造与阶段结果 Schema 兼容的检查对象。"""
    check = {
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
    if execution is not None:
        check["execution"] = execution
    return check


def _result_outcome(
    *,
    status_by_id: dict[str, str],
    required_ids: set[str],
    decision: dict[str, Any] | None,
    redline: set[str],
    inherited_blockers: list[str] | None = None,
) -> dict[str, Any]:
    """按失败关闭原则计算最终 G4 结论。

    红线不可豁免；``exception_scope`` 只覆盖逐项登记的检查，
    工具 ``error`` 不允许被例外洗成通过。上游未放行只封顶结论，
    不改写本阶段任何检查项状态。人工签字环节已移除，结论只由测试证据决定。
    """
    return resolve_outcome(
        status_by_id=status_by_id,
        required_ids=required_ids,
        decision=decision,
        redline=redline,
        inherited_blockers=inherited_blockers,
    )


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
    inherited = (result.get("decision") or {}).get("inherited_blockers") or []
    if inherited:
        lines.extend(["", "## 继承阻断（上游，不计入本阶段检查状态）", ""])
        for item in inherited:
            lines.append(f"- {item}")
    lines.extend(["", "## 前置检查", "", "| 检查 | 结论 | 说明 |", "|---|---|---|"])
    for item in preflight.get("checks", []) or []:
        lines.append(f"| {item.get('id')} | {item.get('status')} | {item.get('message')} |")
    lines.extend(
        [
            "",
            "## 失败关闭规则",
            "",
            "- G3 未放行时 F4 仍执行并留证，但结论最高为 `block`（继承阻断），不得越过独立评审签发。",
            "- 环境、账号、只读数据库、模板完整性或证据不完整时为 `block`，不得写 `pass`。",
            "- 未关闭 P0/P1 缺陷或验证范围登记不完整时不得写 `pass`。",
            "- G4 结论只由测试证据、Oracle 断言和缺陷判定决定；人工签字环节已移除。",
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
        "# F4 分层验证报告",
        "",
        f"> 模块：`{result.get('module')}`  ",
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
    lines.extend(["", "## 5. 验证范围与延期项", "", manual_eval.get("message", "未提供"), ""])
    lines.extend(["", "## 6. G4 检查结论", "", "| 检查 | 结论 | 说明 |", "|---|---|---|"])
    for item in checks:
        lines.append(f"| {item['id']} {item['title']} | {item['status']} | {item['message']} |")
    inherited_blockers = (result.get("decision") or {}).get("inherited_blockers") or []
    if inherited_blockers:
        lines.extend(["", "## 6.1 继承阻断（上游，不计入本阶段检查状态）", ""])
        for item in inherited_blockers:
            lines.append(f"- {item}")
    lines.extend(["", "## 7. 前置检查", "", "| 检查 | 结论 | 说明 |", "|---|---|---|"])
    for item in preflight.get("checks", []) or []:
        lines.append(f"| {item.get('id')} | {item.get('status')} | {item.get('message')} |")
    lines.extend(
        [
            "",
            "## 8. 证据边界",
            "",
            "- 本报告只接受绑定当前 run_id、change_id、commit 和环境指纹的证据。",
            "- `_归档` 中的历史 Oracle、V5 Excel 和旧运行报告不能替代当前执行结果。",
            "- 模板只是 `test-manifest.json` 中登记的执行目录，未执行案例不会被计为通过。",
            "- G4 结论只由测试证据、Oracle 断言和缺陷判定决定；人工签字环节已移除。",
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
    manual_evidence = [artifact_evidence(manual_path, run_dir=run_dir, evidence_type="manual", description="验证范围与延期项登记")]

    definitions = _gate_check_map(gate)
    # 模块级 Oracle 动态展开：profile 声明的 Oracle 若不在全局门禁中，按统一模板补为检查项
    redline_oracles = {
        str(item) for item in ((profile.get("oracle_policy", {}) or {}).get("redline_ids", []) or [])
    }
    # 全局 G4 门禁只声明 VER-* 通用检查；业务 Oracle 一律由本模块 profile 声明。
    # 门禁里残留的其他模块 Oracle（含旧版运行快照）在此剔除，未声明的检查项不参与本模块判定。
    policy = profile.get("oracle_policy", {}) or {}
    module_oracle_ids = {str(x) for x in (policy.get("required_ids", []) or [])} | {
        str(x) for x in (policy.get("optional_ids", []) or [])
    }
    for check_id in list(definitions):
        if check_id in module_oracle_ids:
            continue
        if not check_id.startswith(GENERIC_CHECK_PREFIX):
            definitions.pop(check_id, None)
    oracle_names = {
        str(item.get("oracle_id")): str(item.get("name") or "").strip()
        for item in ((oracle_eval.get("normalized") or {}).get("oracle_results") or [])
        if isinstance(item, dict) and item.get("oracle_id")
    }
    for oracle_id in (oracle_eval.get("checks") or {}):
        if oracle_id in definitions:
            continue
        definitions[oracle_id] = {
            "id": oracle_id,
            # 有业务名称时直接用名称，避免报告里出现“RET-STATE-01 业务 Oracle：RET-STATE-01”。
            "title": oracle_names.get(oracle_id) or f"业务 Oracle：{oracle_id}",
            "required": True,
            "severity": "blocking",
            "source": "automated",
            "adapter": "oracle",
            "redline": oracle_id in redline_oracles,
        }
    checks: list[dict[str, Any]] = []
    upstream_state = preflight.get("upstream") if isinstance(preflight.get("upstream"), dict) else {}
    inherited_blockers = [str(item) for item in (upstream_state.get("blockers") or []) if str(item).strip()]
    if not upstream_state:
        # 兼容旧版前置检查：只有 UPSTREAM-G3 一项时，未通过即视为继承阻断。
        legacy = next((item for item in preflight.get("checks", []) if item.get("id") == "UPSTREAM-G3"), {})
        if legacy and legacy.get("status") != "passed":
            inherited_blockers = [f"UPSTREAM-G3：{legacy.get('message')}"]
    status_by_id: dict[str, tuple[str, str, list[dict[str, Any]]]] = {
        "VER-001": (str(preflight.get("status") or "unconfirmed"), str(preflight.get("message") or ""), preflight_evidence),
        "VER-002": (str(layers_eval.get("status") or "not_run"), str(layers_eval.get("message") or ""), layers_evidence),
        "VER-009": (str(defects_eval.get("status") or "not_run"), str(defects_eval.get("message") or ""), defects_evidence),
        "VER-010": (str(manual_eval.get("status") or "not_run"), str(manual_eval.get("message") or ""), manual_evidence),
    }
    execution_by_id: dict[str, dict[str, Any]] = {
        "VER-002": layers_eval.get("execution") or {},
    }
    for check_id, item in (layers_eval.get("source_results") or {}).items():
        status_by_id[check_id] = (str(item.get("status") or "unconfirmed"), str(item.get("message") or ""), layers_evidence)
        if item.get("execution"):
            execution_by_id[check_id] = item["execution"]
    for oracle_id, item in (oracle_eval.get("checks") or {}).items():
        status_by_id[oracle_id] = (str(item.get("status") or "unconfirmed"), str(item.get("message") or ""), oracle_evidence)

    for check_id, definition in definitions.items():
        # 上游未放行不再把检查写成 not_run：本阶段已经执行过什么就如实记录什么，
        # 上游阻断通过 decision.inherited_blockers 单独表达。
        status, message, evidence = status_by_id.get(check_id, ("not_run", "该检查没有对应的执行结果", layers_evidence))
        check = _make_check(
            definition,
            status=status,
            message=message,
            evidence=evidence,
            timestamp=timestamp,
            execution=execution_by_id.get(check_id),
        )
        source_result = (layers_eval.get("source_results") or {}).get(check_id) or {}
        if source_result.get("applicable") is False:
            check["required"] = False
            check["status"] = "skipped"
            check["message"] = str(source_result.get("message") or message)
        checks.append(check)

    normalized_manual = manual_eval.get("normalized") if isinstance(manual_eval.get("normalized"), dict) else {}
    manual_exception = {
        "exception_id": normalized_manual.get("exception_id"),
        "expires_at": normalized_manual.get("expires_at"),
        "exception_scope": normalized_manual.get("exception_scope") or [],
        "exception_reason": normalized_manual.get("rationale"),
    }
    resolved = _result_outcome(
        status_by_id={item["id"]: str(item["status"]) for item in checks},
        required_ids={item["id"] for item in checks if item.get("required")},
        decision=manual_exception,
        # 红线包含全局门禁声明与模块 profile 声明的 Oracle 红线，两者都不可被例外覆盖
        redline=redline_ids(gate) | redline_oracles,
        inherited_blockers=inherited_blockers,
    )
    outcome = str(resolved["outcome"])
    summary = {key: sum(1 for item in checks if item["status"] == key) for key in ("passed", "failed", "error", "unconfirmed", "not_run", "skipped")}
    summary["total"] = len(checks)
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
            "reason": (
                "F4 自动判定为 " + outcome
                + ("：" + "；".join(resolved["notes"]) if resolved["notes"] else "")
            ),
            "decided_by": "F4自动门禁",
            "decided_at": timestamp,
            "expires_at": normalized_manual.get("expires_at"),
            "exception_id": normalized_manual.get("exception_id"),
            "exception_scope": manual_exception["exception_scope"],
            "exception_reason": normalized_manual.get("rationale"),
            "inherited_blockers": inherited_blockers,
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
    scope = {str(item) for item in (manual.get("exception_scope") or []) if str(item).strip()}
    for oracle_id in required_oracle_ids:
        item = oracle_map.get(oracle_id)
        if not item:
            errors.append(f"F4 缺少必需 Oracle 结果：{oracle_id}")
        elif item.get("status") != "passed":
            # 例外逐项覆盖的 Oracle 允许留作残余风险，但不会因此变成 passed。
            if oracle_id in scope:
                continue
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
    # 人工签字环节已移除：不再检查业务/质量签字、实体打印验收或人工 decision。
    # 例外登记仍按机器事实校验，避免条件通过缺少编号、期限或范围。
    if manual.get("exception_id"):
        if not manual.get("expires_at"):
            errors.append("F4 例外登记缺少 expires_at")
        elif is_expired(manual.get("expires_at")):
            errors.append("F4 例外登记的 expires_at 无效或已过期")
        if not isinstance(manual.get("exception_scope"), list) or not [
            str(item).strip() for item in manual.get("exception_scope") or []
        ]:
            errors.append("F4 例外登记必须逐项列出 exception_scope")
    return errors
