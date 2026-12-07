# -*- coding: utf-8 -*-
"""阶段3结果归一化、失败分类和门禁结果写入。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from adapters.gate_exceptions import redline_ids, resolve_outcome

from .common import now_iso, read_json, sha256_file, write_json, write_text

EXCEPTION_KEYS = ("exception_id", "expires_at", "exception_scope", "exception_reason", "decided_by")

CHECK_TITLES = {
    "SELF-001": "PR、提交和差异范围与需求追溯",
    "SELF-002": "后端编译和打包通过",
    "SELF-003": "前端类型检查和生产构建通过",
    "SELF-004": "Lint通过且无新增未登记问题",
    "SELF-005": "PR人工自审和发现登记完整",
    "SELF-006": "失败和评审发现已分类",
    "SELF-007": "执行前后工作树和差异指纹一致",
    "SEC-001": "无新增Secret、Token或生产凭据",
    "SEC-002": "Semgrep静态代码扫描完成",
    "AI-001": "外部AI评审发现已导入并完成分级处置",
    "ARCH-001": "模块边界和依赖方向未被破坏",
}


def make_check(check_id: str, status: str, message: str, evidence: list[dict[str, Any]], *, source: str = "automated") -> dict[str, Any]:
    """构造标准检查结果。"""
    return {
        "id": check_id,
        "title": CHECK_TITLES.get(check_id, check_id),
        "status": status,
        "severity": "advisory" if check_id == "AI-001" else "blocking",
        "required": check_id != "AI-001",
        "source": source,
        "executed_at": now_iso(),
        "message": message,
        "evidence": evidence,
        "selected_attempt": None,
    }


def classify_failure(check: dict[str, Any], command_results: list[dict[str, Any]], manifest: dict[str, Any]) -> dict[str, Any]:
    """把失败归类为代码、基线、环境或工具问题。"""
    check_id = str(check.get("id") or "")
    message = str(check.get("message") or "")
    if check_id in {"SEC-001", "SEC-002"}:
        category, subtype = "security", "static-analysis"
    elif check_id == "SELF-002":
        category, subtype = "code/build", "backend-build"
    elif check_id == "SELF-003":
        category, subtype = "code/build", "frontend-build"
    elif check_id == "SELF-004":
        category, subtype = "code/style", "lint"
    elif check_id in {"SELF-001", "ARCH-001"}:
        category, subtype = "process/scope", "pr-scope-or-architecture"
    elif check_id == "SELF-005":
        category, subtype = "review/manual", "self-review-incomplete"
    elif check_id == "SELF-007":
        category, subtype = "environment/tool", "worktree-fingerprint"
    elif check_id == "AI-001":
        category, subtype = "ai-review", "external-review-pending"
    else:
        category, subtype = "unknown", "stage3-check"

    if any("不存在" in str(item.get("error") or "") or "未安装" in message for item in command_results):
        category, subtype = "environment/tool", "tool-unavailable"

    return {
        "checkId": check_id,
        "status": check.get("status"),
        "classification": category,
        "subtype": subtype,
        "message": message,
        "owner": manifest.get("owners", {}).get("author") or "待指定",
        "reviewer": manifest.get("owners", {}).get("reviewer") or "待指定",
        "blocking": bool(check.get("required")),
        "evidence": check.get("evidence", []),
    }


def _merge_exception_declaration(stage_dir: Path, decision: dict[str, Any]) -> dict[str, Any]:
    """合并例外声明：先取已有结果，再被 ``exception.json`` 覆盖。

    F2 的例外通常由执行人在运行前写入 ``exception.json``（例如 Lint 基线顺延），
    这样例外是一份可校验的输入，而不是事后改 ``result.md`` 写"通过"。
    """
    merged = {key: (decision or {}).get(key) for key in EXCEPTION_KEYS}
    path = Path(stage_dir) / "exception.json"
    if path.exists():
        try:
            payload = read_json(path)
        except Exception:
            payload = {}
        if isinstance(payload, dict):
            for key in EXCEPTION_KEYS:
                if payload.get(key) is not None:
                    merged[key] = payload[key]
    return merged


def _decision_reason(outcome: str, resolved: dict[str, Any], blocking_findings: list[dict[str, Any]]) -> str:
    """生成可读的阶段3结论理由。"""
    if outcome == "pass":
        return "阶段3自动检查全部必需项通过"
    details = "；".join(resolved.get("notes") or [])
    if blocking_findings:
        details += f"；存在 {len(blocking_findings)} 项未关闭高危发现"
    return f"阶段3结论 {outcome}" + (f"：{details}" if details else "")


def write_stage3_result(
    *,
    run_dir: Path,
    stage_dir: Path,
    manifest: dict[str, Any],
    gate: dict[str, Any],
    check_results: list[dict[str, Any]],
    all_findings: list[dict[str, Any]],
    command_results: list[dict[str, Any]],
    pr_review_payload: dict[str, Any] | None,
    run_notes: dict[str, Any],
) -> dict[str, Any]:
    """写出阶段3全部机器和人工结果。"""
    expected = {item["id"]: item for item in gate.get("checks", [])}
    actual = {item["id"]: item for item in check_results if item.get("id") in expected}
    for check_id, definition in expected.items():
        if check_id not in actual:
            actual[check_id] = make_check(
                check_id,
                "not_run",
                "检查器未生成该检查结果",
                [],
                source=str(definition.get("source") or "automated"),
            )

    checks = [actual[item_id] for item_id in expected]
    required_not_passed = [item["id"] for item in checks if expected[item["id"]].get("required") and item["status"] != "passed"]
    blocking_findings = [
        item for item in all_findings
        if str(item.get("severity") or "").lower() in {"critical", "high"}
        and str(item.get("disposition") or item.get("status") or "") not in {"resolved", "false-positive", "duplicate", "accepted-risk", "passed"}
    ]

    result_path = stage_dir / "result.json"
    existing = read_json(result_path) if result_path.exists() else {}
    decision_input = _merge_exception_declaration(stage_dir, existing.get("decision") or {})
    # 初始化结果里的占位审批人不能被自动阶段原样继承，否则 pass 会被最终校验判为审批人缺失。
    decided_by = str(decision_input.get("decided_by") or "").strip()
    if not decided_by or decided_by == "待指定":
        decided_by = "阶段3自动检查器"
    resolved = resolve_outcome(
        status_by_id={item["id"]: str(item.get("status") or "error") for item in checks},
        required_ids={cid for cid, definition in expected.items() if definition.get("required")},
        decision=decision_input,
        redline=redline_ids(gate),
        extra_blocking=[
            f"{item.get('checkId') or item.get('source') or 'finding'}"
            for item in blocking_findings
        ],
    )
    outcome = resolved["outcome"]
    required_not_passed = resolved["blocking"] + resolved["errors"] + resolved["pending"]

    summary_counts = {key: 0 for key in ("passed", "failed", "error", "unconfirmed", "not_run", "skipped")}
    for item in checks:
        summary_counts[str(item.get("status") or "error")] += 1
    summary = {"total": len(checks), **summary_counts}

    stage_evidence: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for item in checks:
        for evidence_item in item.get("evidence", []):
            path = str(evidence_item.get("path") or "")
            if path and path not in seen_paths:
                seen_paths.add(path)
                stage_evidence.append(evidence_item)

    if pr_review_payload is not None:
        pr_review_path = stage_dir / "pr-review.json"
        write_json(pr_review_path, pr_review_payload)
        stage_evidence.append(
            {
                "type": "pr-review",
                "path": str(pr_review_path.relative_to(run_dir)).replace("\\", "/"),
                "sha256": sha256_file(pr_review_path),
                "redacted": False,
                "description": "PR元数据和外部AI评审结论",
            }
        )

    findings_path = stage_dir / "findings.json"
    write_json(
        findings_path,
        {
            "schema_version": "1.0",
            "generated_at": now_iso(),
            "run_id": manifest.get("run_id"),
            "change_id": manifest.get("change_id"),
            "commit": manifest.get("commit"),
            "findings": all_findings,
            "summary": {
                "total": len(all_findings),
                "critical": sum(1 for item in all_findings if str(item.get("severity")).lower() == "critical"),
                "high": sum(1 for item in all_findings if str(item.get("severity")).lower() == "high"),
                "medium": sum(1 for item in all_findings if str(item.get("severity")).lower() == "medium"),
                "low": sum(1 for item in all_findings if str(item.get("severity")).lower() == "low"),
                "pending": sum(1 for item in all_findings if str(item.get("disposition") or "pending") not in {"resolved", "false-positive", "duplicate", "accepted-risk", "passed"}),
            },
        },
    )
    stage_evidence.append(
        {
            "type": "findings",
            "path": str(findings_path.relative_to(run_dir)).replace("\\", "/"),
            "sha256": sha256_file(findings_path),
            "redacted": False,
            "description": "阶段3全部代码审查发现",
        }
    )

    classification = [
        classify_failure(item, command_results, manifest)
        for item in checks
        if item.get("status") != "passed"
    ]
    classification_path = stage_dir / "failure-classification.json"
    write_json(
        classification_path,
        {
            "schema_version": "1.0",
            "generated_at": now_iso(),
            "run_id": manifest.get("run_id"),
            "change_id": manifest.get("change_id"),
            "checks": classification,
            "summary": {
                "failedChecks": len(classification),
                "blocking": sum(1 for item in classification if item.get("blocking")),
                "unknown": sum(1 for item in classification if item.get("classification") == "unknown"),
            },
        },
    )
    stage_evidence.append(
        {
            "type": "failure-classification",
            "path": str(classification_path.relative_to(run_dir)).replace("\\", "/"),
            "sha256": sha256_file(classification_path),
            "redacted": False,
            "description": "阶段3失败分类",
        }
    )

    gate_results_path = stage_dir / "gate-results.json"
    write_json(
        gate_results_path,
        {
            "schema_version": "1.0",
            "run_id": manifest.get("run_id"),
            "change_id": manifest.get("change_id"),
            "commit": manifest.get("commit"),
            "generated_at": now_iso(),
            "mode": "shadow-deterministic",
            "shadowWouldBlock": outcome in {"block", "not_run", "error"},
            "outcome": outcome,
            "checks": checks,
            "commands": command_results,
            "notes": run_notes,
        },
    )
    stage_evidence.append(
        {
            "type": "gate-results",
            "path": str(gate_results_path.relative_to(run_dir)).replace("\\", "/"),
            "sha256": sha256_file(gate_results_path),
            "redacted": False,
            "description": "阶段3归一化门禁结果",
        }
    )

    result_path = stage_dir / "result.json"
    existing = read_json(result_path) if result_path.exists() else {}
    timestamp = now_iso()
    result = {
        **existing,
        "schema_version": "1.0",
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "flow_id": "F2",
        "gate_id": "G2",
        "module": manifest.get("module"),
        "commit": manifest.get("commit"),
        "working_tree": {
            "status": manifest.get("working_tree", {}).get("status"),
            "diff_hash": manifest.get("working_tree", {}).get("diff_hash"),
        },
        "environment_fingerprint": manifest.get("environment", {}).get("fingerprint"),
        "started_at": run_notes.get("startedAt") or timestamp,
        "finished_at": timestamp,
        "outcome": outcome,
        "checks": checks,
        "evidence": stage_evidence,
        "summary": summary,
        "decision": {
            "outcome": outcome,
            "reason": _decision_reason(outcome, resolved, blocking_findings),
            "decided_by": decided_by,
            "decided_at": timestamp,
            "expires_at": decision_input.get("expires_at"),
            "exception_id": decision_input.get("exception_id"),
            "exception_scope": decision_input.get("exception_scope") or [],
            "exception_reason": decision_input.get("exception_reason"),
        },
        "source_refs": existing.get("source_refs", []),
    }
    write_json(result_path, result)
    write_text(stage_dir / "result.md", render_result_markdown(result, checks, classification, run_notes))
    write_text(stage_dir / "self-check.md", render_self_check_markdown(result, checks, all_findings, run_notes))
    return result


def render_result_markdown(result: dict[str, Any], checks: list[dict[str, Any]], classification: list[dict[str, Any]], notes: dict[str, Any]) -> str:
    """渲染阶段3人工摘要。"""
    lines = [
        "# F2 实现与PR提交前自检结果",
        "",
        f"> 变更号：`{result.get('change_id')}`  ",
        f"> 运行号：`{result.get('run_id')}`  ",
        f"> 门禁：`G2`  ",
        f"> 结论：`{result.get('outcome')}`  ",
        f"> 模式：`{notes.get('mode', '')}`",
        "",
        "## 1. 检查结果",
        "",
        "| 检查 | 结果 | 说明 |",
        "|---|---|---|",
    ]
    for item in checks:
        lines.append(f"| {item['id']} {item['title']} | {item['status']} | {item['message']} |")
    lines.extend(["", "## 2. 失败与发现分类", "", "| 检查 | 分类 | 子类 | 阻断 | 说明 |", "|---|---|---|---|---|"])
    if classification:
        for item in classification:
            lines.append(f"| {item['checkId']} | {item['classification']} | {item['subtype']} | {item['blocking']} | {item['message']} |")
    else:
        lines.append("| - | - | - | - | 无未通过检查 |")
    lines.extend(
        [
            "",
            "## 3. 阶段边界",
            "",
            "- 本阶段执行编译、类型检查、生产构建、Lint、Semgrep、Secret、外部AI评审导入和人工PR自审。",
            "- 本阶段不执行订单单元测试、组件测试、API、数据库、UI和业务Oracle。",
            "- 本阶段通过不代表G2硬门禁、独立评审或系统准出已经通过。",
            "",
            "## 4. 产物",
            "",
            "- `gate-results.json`",
            "- `failure-classification.json`",
            "- `findings.json`",
            "- `pr-review.json`",
            "- `self-review.json`",
            "- `raw/`",
            "",
        ]
    )
    return "\n".join(lines)


def render_self_check_markdown(result: dict[str, Any], checks: list[dict[str, Any]], findings: list[dict[str, Any]], notes: dict[str, Any]) -> str:
    """渲染提交前自审摘要。"""
    lines = [
        "# 阶段3 PR提交前自审",
        "",
        f"> 结论：`{result.get('outcome')}`  ",
        f"> 审查模式：`{notes.get('mode', '')}`  ",
        f"> 需求编号：`{', '.join(notes.get('requirementIds', [])) or '未识别'}`  ",
        f"> 变更文件数：`{notes.get('changedFileCount', 0)}`",
        "",
        "| 检查 | 状态 | 证据数量 |",
        "|---|---|---:|",
    ]
    for item in checks:
        lines.append(f"| {item['id']} | {item['status']} | {len(item.get('evidence', []))} |")
    lines.extend(["", "## 审查发现", "", "| 来源 | 严重级别 | 文件 | 说明 | 状态 |", "|---|---|---|---|---|"])
    if findings:
        for item in findings:
            file_value = item.get("file") or "-"
            line_value = f":{item.get('line')}" if item.get("line") else ""
            lines.append(
                f"| {item.get('source', '-')} | {item.get('severity', '-')} | `{file_value}{line_value}` | {item.get('message', '')} | {item.get('disposition', item.get('status', '-'))} |"
            )
    else:
        lines.append("| - | - | - | 未发现阻断项 | - |")
    lines.append("")
    return "\n".join(lines)