# -*- coding: utf-8 -*-
"""独立评审检查单、裁定和阶段4结果写入。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from adapters.f2_pr_selfcheck.common import now_iso, read_json, sha256_file, write_json, write_text
from adapters.gate_exceptions import (
    load_stage_gate,
    redline_ids,
    resolve_outcome,
    upstream_gate_state,
)


CHECK_TITLES = {
    "REV-001": "评审人独立于实现作者",
    "REV-002": "代码变更可追溯到需求编号",
    "REV-003": "实现与方案、契约和架构边界一致",
    "REV-004": "权限、安全、Secret和数据保护无高风险缺口",
    "REV-005": "测试有效覆盖关键分支、异常和业务Oracle",
    "REV-006": "AI和自动探索疑点已复核、关闭或登记",
    "REV-007": "G0-G2证据完整并绑定当前提交",
    "REV-008": "未关闭发现均有严重级别、责任人和期限",
    "REV-009": "当前提交静态安全扫描和SARIF证据完整",
    "REV-010": "独立评审检查单完整",
    "REV-011": "G3裁定、合并建议和例外可执行",
}
CLOSED_DISPOSITIONS = {"resolved", "false-positive", "duplicate", "accepted-risk", "passed"}
ALLOWED_CHECK_RESULTS = {"passed", "failed", "not_applicable"}


def make_review_check(check_id: str, status: str, message: str, evidence: list[dict[str, Any]], *, source: str = "automated") -> dict[str, Any]:
    """构造阶段4标准检查结果。"""
    return {
        "id": check_id,
        "title": CHECK_TITLES.get(check_id, check_id),
        "status": status,
        "severity": "blocking",
        "required": True,
        "source": source,
        "executed_at": now_iso(),
        "message": message,
        "evidence": evidence,
        "selected_attempt": None,
    }


def _evidence(path: Path, run_dir: Path, evidence_type: str, description: str) -> dict[str, Any]:
    """构造运行目录相对证据对象。"""
    return {
        "type": evidence_type,
        "path": path.resolve().relative_to(run_dir.resolve()).as_posix(),
        "sha256": sha256_file(path),
        "redacted": False,
        "description": description,
    }


def build_checklist_template(required_ids: list[str], *, reviewer: str = "", author: str = "") -> dict[str, Any]:
    """生成独立评审检查单模板。"""
    return {
        "schema_version": "1.0",
        "reviewer": reviewer,
        "author": author,
        "reviewed_at": now_iso(),
        "independent": bool(reviewer and author and reviewer != author),
        "checklist": [
            {"id": item_id, "result": "failed", "note": "请填写评审结论和依据"}
            for item_id in required_ids
        ],
        "findings": [],
    }


def _normalize_findings(payload: list[Any], *, reviewer: str) -> list[dict[str, Any]]:
    """把人工评审发现规范化为统一结构。"""
    findings: list[dict[str, Any]] = []
    for index, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            continue
        disposition = str(item.get("disposition") or item.get("status") or "pending").lower()
        findings.append(
            {
                "id": str(item.get("id") or f"REVIEW-{index:04d}"),
                "source": "independent-review",
                "provider": reviewer,
                "tool_version": "manual",
                "rule_id": str(item.get("rule_id") or item.get("ruleId") or "manual-review"),
                "severity": str(item.get("severity") or "medium").lower(),
                "file": item.get("file"),
                "line": item.get("line"),
                "message": str(item.get("message") or item.get("description") or "").strip(),
                "status": "passed" if disposition in CLOSED_DISPOSITIONS else "unconfirmed",
                "disposition": disposition,
                "owner": item.get("owner"),
                "due_at": item.get("due_at") or item.get("dueAt"),
                "evidence": item.get("evidence"),
            }
        )
    return findings


def validate_review_checklist(
    *,
    review_file: Path | None,
    required_ids: list[str],
    reviewer: str,
    author: str,
    allow_not_applicable: bool,
    stage_dir: Path,
    run_dir: Path,
) -> dict[str, Any]:
    """校验独立评审检查单并复制到阶段目录。"""
    template_path = stage_dir / "review-checklist.template.json"
    if not review_file or not review_file.exists():
        write_json(template_path, build_checklist_template(required_ids, reviewer=reviewer, author=author))
        check_map = {
            item_id: {"status": "failed", "message": "未提供独立评审检查单"}
            for item_id in required_ids
        }
        return {
            "status": "failed",
            "message": "未提供独立评审检查单；已生成 review-checklist.template.json",
            "check_map": check_map,
            "findings": [],
            "payload": None,
            "evidence": [_evidence(template_path, run_dir, "review-checklist-template", "独立评审检查单模板")],
        }

    try:
        payload = read_json(review_file)
    except Exception as exc:
        return {
            "status": "failed",
            "message": f"独立评审检查单无法读取：{exc}",
            "check_map": {item_id: {"status": "failed", "message": str(exc)} for item_id in required_ids},
            "findings": [],
            "payload": None,
            "evidence": [],
        }
    if not isinstance(payload, dict):
        return {
            "status": "failed",
            "message": "独立评审检查单顶层必须是对象",
            "check_map": {item_id: {"status": "failed", "message": "检查单结构非法"} for item_id in required_ids},
            "findings": [],
            "payload": None,
            "evidence": [],
        }

    errors: list[str] = []
    if payload.get("schema_version") != "1.0":
        errors.append("schema_version必须为1.0")
    payload_reviewer = str(payload.get("reviewer") or "").strip()
    if not payload_reviewer:
        errors.append("reviewer不能为空")
    elif payload_reviewer != reviewer:
        errors.append("检查单reviewer与本次独立评审人不一致")
    payload_author = str(payload.get("author") or "").strip()
    if payload_author and payload_author != author:
        errors.append("检查单author与运行清单实现作者不一致")
    independent = bool(payload.get("independent")) and bool(reviewer) and reviewer != author
    if not independent:
        errors.append("评审人必须独立于实现作者")
    reviewed_at = str(payload.get("reviewed_at") or "").strip()
    try:
        datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
    except Exception:
        errors.append("reviewed_at必须是ISO 8601时间")

    checklist = payload.get("checklist")
    if not isinstance(checklist, list):
        errors.append("checklist必须是数组")
        checklist = []
    by_id = {str(item.get("id")): item for item in checklist if isinstance(item, dict)}
    check_map: dict[str, dict[str, str]] = {}
    for item_id in required_ids:
        item = by_id.get(item_id)
        if not item:
            errors.append(f"缺少评审项：{item_id}")
            check_map[item_id] = {"status": "failed", "message": "缺少评审项"}
            continue
        result = str(item.get("result") or "")
        note = str(item.get("note") or "").strip()
        if result == "not_applicable" and not allow_not_applicable:
            errors.append(f"评审项不允许不适用：{item_id}")
            check_map[item_id] = {"status": "failed", "message": "不允许标记不适用"}
        elif result not in ALLOWED_CHECK_RESULTS:
            errors.append(f"评审项结果非法：{item_id}={result}")
            check_map[item_id] = {"status": "failed", "message": f"结果非法：{result}"}
        elif result == "failed":
            errors.append(f"评审项未通过：{item_id}")
            check_map[item_id] = {"status": "failed", "message": note or "评审项未通过"}
        elif not note:
            errors.append(f"评审项缺少依据：{item_id}")
            check_map[item_id] = {"status": "failed", "message": "缺少评审依据"}
        else:
            check_map[item_id] = {"status": "passed", "message": note}

    raw_findings = payload.get("findings", [])
    if not isinstance(raw_findings, list):
        errors.append("findings必须是数组")
        raw_findings = []
    findings = _normalize_findings(raw_findings, reviewer=reviewer)
    for finding in findings:
        if finding["disposition"] in CLOSED_DISPOSITIONS:
            continue
        if not str(finding.get("owner") or "").strip() or not str(finding.get("due_at") or "").strip():
            errors.append(f"未关闭发现缺少责任人或期限：{finding['id']}")
            check_map["REV-008"] = {"status": "failed", "message": "存在未关闭但缺少责任人或期限的发现"}

    output = stage_dir / "review-checklist.json"
    write_json(output, payload)
    status = "failed" if errors else "passed"
    return {
        "status": status,
        "message": "独立评审检查单完整" if status == "passed" else "；".join(errors),
        "check_map": check_map,
        "findings": findings,
        "payload": payload,
        "evidence": [_evidence(output, run_dir, "review-checklist", "独立评审检查单")],
    }


def build_decision_template(*, reviewer: str) -> dict[str, Any]:
    """生成G3裁定模板。"""
    return {
        "schema_version": "1.0",
        "reviewer": reviewer,
        "decided_at": now_iso(),
        "decision": "block",
        "merge_recommendation": "请填写允许、条件允许或阻断",
        "rationale": "请填写裁定理由",
        "approver": reviewer,
        "conditions": [],
        "exception_id": None,
        "expires_at": None,
        "residual_risks": [],
    }


def render_decision_markdown(payload: dict[str, Any] | None, message: str) -> str:
    """渲染可查的G3裁定文档。"""
    data = payload or {}
    lines = [
        "# G3独立评审裁定",
        "",
        f"> 状态：`{'已填写' if payload else '待填写'}`  ",
        f"> 说明：{message}",
        "",
        "| 字段 | 内容 |",
        "|---|---|",
        f"| 评审人 | {data.get('reviewer') or ''} |",
        f"| 审批人 | {data.get('approver') or ''} |",
        f"| 裁定时间 | {data.get('decided_at') or ''} |",
        f"| 裁定 | {data.get('decision') or ''} |",
        f"| 合并建议 | {data.get('merge_recommendation') or ''} |",
        f"| 例外编号 | {data.get('exception_id') or ''} |",
        f"| 到期时间 | {data.get('expires_at') or ''} |",
        "",
        "## 理由",
        "",
        str(data.get("rationale") or "待填写"),
        "",
        "## 条件",
        "",
    ]
    conditions = data.get("conditions") or []
    lines.extend([f"- {item}" for item in conditions] if conditions else ["- 无"])
    lines.extend(["", "## 残余风险", ""])
    risks = data.get("residual_risks") or []
    lines.extend([f"- {item}" for item in risks] if risks else ["- 无"])
    return "\n".join(lines) + "\n"


def validate_review_decision(
    *,
    decision_file: Path | None,
    reviewer: str,
    stage_dir: Path,
    run_dir: Path,
) -> dict[str, Any]:
    """校验G3裁定并生成review-decision.md。"""
    template_path = stage_dir / "review-decision.template.json"
    markdown_path = stage_dir / "review-decision.md"
    if not decision_file or not decision_file.exists():
        payload = build_decision_template(reviewer=reviewer)
        write_json(template_path, payload)
        write_text(markdown_path, render_decision_markdown(None, "未提供裁定文件，G3不得放行"))
        return {
            "status": "failed",
            "message": "未提供G3裁定文件",
            "payload": None,
            "requested_outcome": "block",
            "evidence": [
                _evidence(template_path, run_dir, "review-decision-template", "G3裁定模板"),
                _evidence(markdown_path, run_dir, "review-decision", "G3裁定文档"),
            ],
        }
    try:
        payload = read_json(decision_file)
    except Exception as exc:
        write_text(markdown_path, render_decision_markdown(None, f"裁定文件读取失败：{exc}"))
        return {
            "status": "failed",
            "message": f"G3裁定文件读取失败：{exc}",
            "payload": None,
            "requested_outcome": "block",
            "evidence": [_evidence(markdown_path, run_dir, "review-decision", "G3裁定文档")],
        }
    if not isinstance(payload, dict):
        write_text(markdown_path, render_decision_markdown(None, "裁定文件顶层必须是对象"))
        return {
            "status": "failed",
            "message": "G3裁定文件顶层必须是对象",
            "payload": None,
            "requested_outcome": "block",
            "evidence": [_evidence(markdown_path, run_dir, "review-decision", "G3裁定文档")],
        }

    errors: list[str] = []
    if payload.get("schema_version") != "1.0":
        errors.append("schema_version必须为1.0")
    if str(payload.get("reviewer") or "").strip() != reviewer:
        errors.append("裁定reviewer与本次独立评审人不一致")
    if not str(payload.get("approver") or "").strip():
        errors.append("approver不能为空")
    decided_at = str(payload.get("decided_at") or "").strip()
    try:
        datetime.fromisoformat(decided_at.replace("Z", "+00:00"))
    except Exception:
        errors.append("decided_at必须是ISO 8601时间")
    decision = str(payload.get("decision") or "").lower()
    if decision not in {"allow", "conditional", "block"}:
        errors.append("decision必须为allow、conditional或block")
    if not str(payload.get("rationale") or "").strip():
        errors.append("rationale不能为空")
    if not str(payload.get("merge_recommendation") or "").strip():
        errors.append("merge_recommendation不能为空")
    if decision == "conditional":
        if not payload.get("conditions"):
            errors.append("条件通过必须填写conditions")
        if not str(payload.get("exception_id") or "").strip():
            errors.append("条件通过必须填写exception_id")
        if not str(payload.get("expires_at") or "").strip():
            errors.append("条件通过必须填写expires_at")
        scope = payload.get("exception_scope")
        if not isinstance(scope, list) or not [str(item).strip() for item in scope if str(item).strip()]:
            errors.append("条件通过必须逐项填写exception_scope，不得整阶段笼统条件通过")
    if decision == "block" and not str(payload.get("rationale") or "").strip():
        errors.append("阻断裁定必须填写理由")

    write_text(markdown_path, render_decision_markdown(payload, "；".join(errors) or "裁定字段完整"))
    output = stage_dir / "review-decision.json"
    write_json(output, payload)
    status = "failed" if errors else "passed"
    requested_outcome = {"allow": "pass", "conditional": "conditional_pass", "block": "block"}.get(decision, "block")
    return {
        "status": status,
        "message": "G3裁定字段完整" if status == "passed" else "；".join(errors),
        "payload": payload,
        "requested_outcome": requested_outcome,
        "evidence": [
            _evidence(output, run_dir, "review-decision-json", "G3机器裁定"),
            _evidence(markdown_path, run_dir, "review-decision", "G3人工裁定文档"),
        ],
    }


def validate_prior_evidence(*, run_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """校验G0-G2结果和证据绑定当前提交。

    产物完整性与上游门禁结论分开返回：产物缺失或未绑定当前提交属于评审自身
    可判定的证据问题；上游结论未放行只作为 ``blockers`` 交给 G3 结论封顶，
    不把 REV-002/REV-007 改写成 failed——否则 G2 一次阻断会让 G3 的检查项
    失去独立含义。
    """
    stage_results: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    blockers: list[str] = []
    upstream_outcomes: dict[str, str] = {}
    expected_commit = str(manifest.get("commit") or "")
    for flow_id in ("F0", "F1", "F2"):
        stage = next((item for item in manifest.get("stages", []) if item.get("flow_id") == flow_id), None)
        path = run_dir / str((stage or {}).get("result_path") or "")
        if not stage or not path.exists():
            errors.append(f"{flow_id}结果不存在")
            continue
        try:
            result = read_json(path)
        except Exception as exc:
            errors.append(f"{flow_id}结果读取失败：{exc}")
            continue
        stage_results[flow_id] = result
        upstream_outcomes[flow_id] = str(result.get("outcome") or "")
        upstream = upstream_gate_state(
            result,
            gate=load_stage_gate(run_dir, stage),
            label=flow_id,
        )
        if not upstream["ok"]:
            blockers.append(f"{flow_id} 未放行：{upstream['message']}")
        result_commit = str(result.get("commit") or "")
        if expected_commit and result_commit != expected_commit:
            errors.append(f"{flow_id}结果未绑定当前提交")
        for item in result.get("evidence", []) or []:
            evidence_path = item.get("path")
            if evidence_path and not (run_dir / str(evidence_path)).exists():
                errors.append(f"{flow_id}证据不存在：{evidence_path}")

    requirement_ids: list[str] = []
    f2_stage = next((item for item in manifest.get("stages", []) if item.get("flow_id") == "F2"), None)
    if f2_stage:
        gate_results = (run_dir / str(f2_stage.get("result_path") or "")).parent / "gate-results.json"
        if gate_results.exists():
            try:
                notes = read_json(gate_results).get("notes", {}) or {}
                requirement_ids = list(notes.get("requirementIds", []) or [])
            except Exception:
                pass
    if not requirement_ids:
        errors.append("F2未记录需求编号，无法完成需求追溯")
    status = "passed" if not errors else "failed"
    evidence_items: list[dict[str, Any]] = []
    for flow_id in ("F0", "F1", "F2"):
        stage = next((item for item in manifest.get("stages", []) if item.get("flow_id") == flow_id), None)
        if not stage:
            continue
        path = run_dir / str(stage.get("result_path") or "")
        if path.exists():
            evidence_items.append(_evidence(path, run_dir, "upstream-result", f"{flow_id} 阶段结果（绑定 {expected_commit[:12]}）"))
    return {
        "status": status,
        "message": "G0-G2证据完整并绑定当前提交" if status == "passed" else "；".join(errors),
        "blockers": blockers,
        "upstream_outcomes": upstream_outcomes,
        "requirement_ids": requirement_ids,
        "results": stage_results,
        "evidence": evidence_items,
    }


def write_stage4_result(
    *,
    run_dir: Path,
    stage_dir: Path,
    manifest: dict[str, Any],
    gate: dict[str, Any],
    checks: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    codeql: dict[str, Any],
    checklist: dict[str, Any],
    decision: dict[str, Any],
    notes: dict[str, Any],
    inherited_blockers: list[str] | None = None,
) -> dict[str, Any]:
    """写入阶段4全部机器和人工证据。

    ``inherited_blockers`` 来自 G0-G2 未放行。它只把 G3 结论封顶为 block，
    不修改任何检查项状态，保证 REV-002/REV-007 只表达评审自身的证据判断。
    """
    expected = {item["id"]: item for item in gate.get("checks", [])}
    actual = {item["id"]: item for item in checks}
    for check_id, definition in expected.items():
        if check_id not in actual:
            actual[check_id] = make_review_check(
                check_id,
                "not_run",
                "检查器未生成该检查结果",
                [],
                source=str(definition.get("source") or "automated"),
            )
        actual[check_id]["title"] = CHECK_TITLES.get(check_id, check_id)
        actual[check_id]["required"] = bool(definition.get("required", True))
        actual[check_id]["severity"] = str(definition.get("severity") or "blocking")
        actual[check_id]["source"] = str(definition.get("source") or actual[check_id].get("source") or "automated")
    ordered_checks = [actual[item_id] for item_id in expected]
    blocking_findings = [
        item for item in findings
        if str(item.get("severity") or "").lower() in {"critical", "high"}
        and str(item.get("disposition") or "pending").lower() not in CLOSED_DISPOSITIONS
    ]
    decision_payload = decision.get("payload") or {
        "decision": "block",
        "rationale": decision.get("message"),
        "approver": None,
        "conditions": [],
        "exception_id": None,
        "expires_at": None,
        "exception_scope": [],
    }
    requested_outcome = str(decision.get("requested_outcome") or "block")
    resolved = resolve_outcome(
        status_by_id={item["id"]: str(item.get("status") or "error") for item in ordered_checks},
        required_ids={cid for cid, definition in expected.items() if definition.get("required", True)},
        decision=decision_payload,
        redline=redline_ids(gate),
        extra_blocking=[
            str(item.get("message") or item.get("checkId") or "finding")
            for item in blocking_findings
        ],
        inherited_blockers=inherited_blockers,
    )
    outcome = resolved["outcome"]
    if requested_outcome == "block":
        outcome = "block"
    required_not_passed = resolved["blocking"] + resolved["errors"] + resolved["pending"]

    timestamp = now_iso()
    summary_counts = {key: 0 for key in ("passed", "failed", "error", "unconfirmed", "not_run", "skipped")}
    for item in ordered_checks:
        status = str(item.get("status") or "error")
        summary_counts[status] = summary_counts.get(status, 0) + 1

    findings_path = stage_dir / "findings.json"
    write_json(
        findings_path,
        {
            "schema_version": "1.0",
            "generated_at": timestamp,
            "run_id": manifest.get("run_id"),
            "change_id": manifest.get("change_id"),
            "commit": manifest.get("commit"),
            "findings": findings,
            "summary": {
                "total": len(findings),
                "blocking": len(blocking_findings),
                "critical": sum(1 for item in findings if str(item.get("severity")).lower() == "critical"),
                "high": sum(1 for item in findings if str(item.get("severity")).lower() == "high"),
                "medium": sum(1 for item in findings if str(item.get("severity")).lower() == "medium"),
                "low": sum(1 for item in findings if str(item.get("severity")).lower() == "low"),
            },
        },
    )
    codeql_findings_path = stage_dir / "codeql-findings.json"
    write_json(codeql_findings_path, codeql.get("findings", []))
    # 静态安全扫描的归一化发现单独落一份，REV-009 换工具后历史产物仍可对照。
    static_findings_path = stage_dir / "static-findings.json"
    write_json(
        static_findings_path,
        {
            "schema_version": "1.0",
            "generated_at": timestamp,
            "tool": (codeql.get("metadata") or {}).get("tool") or "unknown",
            "metadata": codeql.get("metadata") or {},
            "findings": codeql.get("findings", []),
            "summary": {
                "total": len(codeql.get("findings", []) or []),
                "blocking": sum(
                    1
                    for item in codeql.get("findings", []) or []
                    if str(item.get("severity") or "").upper() in {"CRITICAL", "HIGH", "ERROR"}
                ),
            },
        },
    )

    evidence_items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in ordered_checks:
        for evidence_item in item.get("evidence", []):
            path = str(evidence_item.get("path") or "")
            if path and path not in seen:
                seen.add(path)
                evidence_items.append(evidence_item)
    for path, evidence_type, description in (
        (findings_path, "findings", "阶段4全部发现"),
        (codeql_findings_path, "codeql-findings", "静态安全扫描归一化发现"),
        (static_findings_path, "static-findings", "静态安全扫描证据和工具元数据"),
    ):
        entry = _evidence(path, run_dir, evidence_type, description)
        if entry["path"] not in seen:
            evidence_items.append(entry)
            seen.add(entry["path"])

    decision_summary = {
        "outcome": outcome,
        "reason": (
            "G3独立评审通过" if outcome == "pass"
            else "G3条件通过" if outcome == "conditional_pass"
            else f"G3阻断：{', '.join(required_not_passed) or decision.get('message') or '存在阻断发现'}"
        ),
        "decided_by": decision_payload.get("approver") or decision_payload.get("reviewer") or "待指定",
        "decided_at": decision_payload.get("decided_at") or timestamp,
        "expires_at": decision_payload.get("expires_at"),
        "exception_id": decision_payload.get("exception_id"),
        "exception_scope": decision_payload.get("exception_scope") or [],
        "exception_reason": decision_payload.get("rationale"),
        "merge_recommendation": decision_payload.get("merge_recommendation"),
        "inherited_blockers": resolved.get("inherited_blockers") or [],
    }
    result = {
        "schema_version": "1.0",
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "flow_id": "F3",
        "gate_id": "G3",
        "module": manifest.get("module"),
        "commit": manifest.get("commit"),
        "working_tree": manifest.get("working_tree", {}),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
        "started_at": notes.get("startedAt") or timestamp,
        "finished_at": timestamp,
        "outcome": outcome,
        "checks": ordered_checks,
        "evidence": evidence_items,
        "summary": {"total": len(ordered_checks), **summary_counts},
        "decision": decision_summary,
        "notes": notes,
        "codeql": codeql.get("metadata", {}),
        "source_refs": [],
    }
    result_path = stage_dir / "result.json"
    write_json(result_path, result)
    write_text(stage_dir / "result.md", render_stage4_markdown(result, ordered_checks, findings, codeql, notes))
    write_text(stage_dir / "review-report.md", render_review_report(result, ordered_checks, findings, codeql, checklist, decision, notes))
    return result


def render_stage4_markdown(
    result: dict[str, Any],
    checks: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    codeql: dict[str, Any],
    notes: dict[str, Any],
) -> str:
    """渲染阶段4人工摘要。"""
    lines = [
        "# F3 独立评审验证结果",
        "",
        f"> 变更号：`{result.get('change_id')}`  ",
        f"> 运行号：`{result.get('run_id')}`  ",
        f"> 门禁：`G3`  ",
        f"> 结论：`{result.get('outcome')}`  ",
        f"> 评审人：`{notes.get('reviewer', '')}`  ",
        f"> CodeQL：`{codeql.get('status')}`",
        "",
        "## 1. 检查结果",
        "",
        "| 检查 | 结论 | 说明 | 证据数 |",
        "|---|---|---|---:|",
    ]
    for item in checks:
        lines.append(f"| {item['id']} {item['title']} | {item['status']} | {item['message']} | {len(item.get('evidence', []))} |")
    lines.extend(["", "## 2. 发现", "", "| 来源 | 严重级别 | 文件/行 | 说明 | 处置 |", "|---|---|---|---|---|"])
    if findings:
        for item in findings:
            location = f"{item.get('file') or '-'}:{item.get('line') or '-'}"
            lines.append(f"| {item.get('source')} | {item.get('severity')} | `{location}` | {item.get('message')} | {item.get('disposition')} |")
    else:
        lines.append("| - | - | - | 无发现 | - |")
    lines.extend(["", "## 3. 产物", "", "- `review-report.md`", "- `review-decision.md`", "- `findings.json`", "- `codeql-findings.json`", "- `result.json`", "- `raw/`", ""])
    return "\n".join(lines)


def render_review_report(
    result: dict[str, Any],
    checks: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    codeql: dict[str, Any],
    checklist: dict[str, Any],
    decision: dict[str, Any],
    notes: dict[str, Any],
) -> str:
    """渲染独立评审报告。"""
    decision_payload = decision.get("payload") or {}
    lines = [
        "# 订单管理F3独立评审报告",
        "",
        f"> 结论：`{result.get('outcome')}`  ",
        f"> 实现作者：`{notes.get('author', '')}`  ",
        f"> 独立评审人：`{notes.get('reviewer', '')}`  ",
        f"> 检查单状态：`{checklist.get('status')}`  ",
        f"> G3裁定：`{decision_payload.get('decision') or 'block'}`",
        "",
        "## CodeQL证据",
        "",
        "| 字段 | 内容 |",
        "|---|---|",
        f"| 状态 | {codeql.get('status')} |",
        f"| 消息 | {codeql.get('message')} |",
        f"| CodeQL版本 | {(codeql.get('metadata') or {}).get('codeql_version')} |",
        f"| 查询包版本 | {(codeql.get('metadata') or {}).get('query_pack_version')} |",
        f"| 可用作当前证据 | {(codeql.get('metadata') or {}).get('usable_as_current_evidence')} |",
        f"| 工作树指纹 | {(codeql.get('metadata') or {}).get('worktree_fingerprint')} |",
        "",
        "## 检查结论",
        "",
        "| 检查 | 结论 | 说明 |",
        "|---|---|---|",
    ]
    for item in checks:
        lines.append(f"| {item['id']} | {item['status']} | {item['message']} |")
    lines.extend(["", "## 发现与处置", "", "| 编号 | 来源 | 严重级别 | 状态 | 责任人 | 期限 |", "|---|---|---|---|---|---|"])
    if findings:
        for item in findings:
            lines.append(f"| {item.get('id')} | {item.get('source')} | {item.get('severity')} | {item.get('disposition')} | {item.get('owner') or '-'} | {item.get('due_at') or '-'} |")
    else:
        lines.append("| - | - | - | - | - | - |")
    lines.extend(["", "## 阶段边界", "", "- CodeQL、评审检查单和G3裁定均绑定当前运行和提交。", "- 工作树不干净或提交不一致时，CodeQL结果只具备预览价值，不得作为G3放行证据。", "- 私有仓库使用CodeQL前必须确认GitHub Code Security或GitHub Advanced Security许可。", ""])
    return "\n".join(lines)
