# -*- coding: utf-8 -*-
"""run 级问题台账。

把 F0-F4 各阶段的非通过检查、Oracle 断言、缺陷单和继承阻断汇总成一份清单，
回答"这一轮到底发现了多少问题、分布在哪一层、哪些阻断、谁负责"。
台账只从 ``result.json`` 反推，不手工维护。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from adapters.f2_pr_selfcheck.common import read_json, write_json, write_text

FLOW_LABELS = {
    "F0": "需求与风险",
    "F1": "方案与计划",
    "F2": "实现与自检",
    "F3": "独立评审",
    "F4": "分层验证",
}
PASSING = {"passed", "skipped"}
# 检查项到层级/证据源的静态映射，仅用于台账展示。
CHECK_LAYER = {"VER-002": "L0-L5"}
ORACLE_LAYER = {
    "PRD-LIST-01": "L2",
    "PRD-DETAIL-01": "L4",
    "PRD-DELETE-01": "L4",
    "PRD-AUTH-01": "L4",
}
AGGREGATE_CHECKS = {"VER-003", "VER-004", "VER-005", "VER-006", "VER-007", "VER-008"}
CHECK_SOURCE = {
    "VER-001": "environment",
    "VER-002": "layers",
    "VER-003": "ui",
    "VER-004": "api",
    "VER-005": "db",
    "VER-006": "file",
    "VER-007": "permission",
    "VER-008": "concurrency",
    "VER-009": "defects",
    "VER-010": "manual",
}


def _first_evidence_path(items: list[Any]) -> str | None:
    """取第一条证据的路径。"""
    for item in items or []:
        if isinstance(item, dict) and item.get("path"):
            return str(item["path"])
    return None


def _stage_paths(run_dir: Path, manifest: dict[str, Any]) -> list[tuple[str, dict[str, Any], Path | None]]:
    """返回各阶段 flow_id、结果与阶段目录。"""
    rows: list[tuple[str, dict[str, Any], Path | None]] = []
    for stage in manifest.get("stages", []) or []:
        flow_id = str(stage.get("flow_id") or "")
        result_path = run_dir / str(stage.get("result_path") or "")
        if not result_path.exists():
            continue
        try:
            result = read_json(result_path)
        except Exception:
            continue
        rows.append((flow_id, result, result_path.parent))
    return rows


def build_findings(run_dir: Path) -> dict[str, Any]:
    """从 run 目录汇总问题台账。"""
    run_dir = Path(run_dir)
    manifest = read_json(run_dir / "run-manifest.json")
    findings: list[dict[str, Any]] = []
    defects: list[dict[str, Any]] = []
    inherited: list[dict[str, Any]] = []
    sequence = 0

    def add(**fields: Any) -> None:
        nonlocal sequence
        sequence += 1
        findings.append({"finding_id": f"FND-{sequence:03d}", **fields})

    stages = _stage_paths(run_dir, manifest)
    oracle_assertions: dict[str, list[dict[str, Any]]] = {}
    oracle_ids: set[str] = set()
    for flow_id, result, stage_dir in stages:
        if flow_id != "F4" or stage_dir is None:
            continue
        oracle_path = stage_dir / "oracle-results.json"
        if not oracle_path.exists():
            continue
        try:
            document = read_json(oracle_path)
        except Exception:
            continue
        for oracle in document.get("oracle_results", []) or []:
            oracle_id = str(oracle.get("oracle_id") or "")
            if not oracle_id:
                continue
            oracle_ids.add(oracle_id)
            oracle_assertions[oracle_id] = list(oracle.get("assertions", []) or [])

    for flow_id, result, stage_dir in stages:
        stage_label = FLOW_LABELS.get(flow_id, flow_id)
        decision = result.get("decision") if isinstance(result.get("decision"), dict) else {}
        covered = {str(item) for item in decision.get("exception_scope", []) or []}
        for blocker in decision.get("inherited_blockers", []) or []:
            inherited.append({"stage": flow_id, "message": str(blocker)})
        for check in result.get("checks", []) or []:
            check_id = str(check.get("id") or "")
            status = str(check.get("status") or "")
            if status in PASSING:
                continue
            if check_id in oracle_ids:
                # Oracle 级汇总不单独记一条，避免与断言级重复计数。
                continue
            # 证据源汇总项（VER-003~008）的失败由断言级发现承担，这里不重复计为阻断，
            # 但仍进入分布统计，避免"只看到断言、看不到哪一层没通过"。
            aggregate = check_id in AGGREGATE_CHECKS
            is_blocking = (
                status in {"failed", "error"}
                and str(check.get("severity")) == "blocking"
                and not aggregate
                and check_id not in covered
            )
            add(
                stage=flow_id,
                stage_name=stage_label,
                layer=CHECK_LAYER.get(check_id),
                source=CHECK_SOURCE.get(check_id, str(check.get("source") or "")),
                requirement_id=None,
                check_id=check_id,
                assertion_id=None,
                title=str(check.get("title") or check_id),
                status=status,
                kind="aggregate" if aggregate else "check",
                severity="blocking" if str(check.get("severity")) == "blocking" else str(check.get("severity") or "advisory"),
                blocking=is_blocking,
                exception_id=decision.get("exception_id") if check_id in covered else None,
                evidence_ref=_first_evidence_path(check.get("evidence") or []),
                defect_id=None,
                owner=None,
                due=None,
                origin="own",
                message=str(check.get("message") or ""),
            )

    for oracle_id, assertions in oracle_assertions.items():
        for assertion in assertions:
            status = str(assertion.get("status") or "")
            if status in PASSING:
                continue
            add(
                stage="F4",
                stage_name=FLOW_LABELS["F4"],
                layer=ORACLE_LAYER.get(oracle_id),
                source=str(assertion.get("source") or ""),
                requirement_id=oracle_id,
                check_id=oracle_id,
                assertion_id=str(assertion.get("assertion_id") or ""),
                title=str(assertion.get("title") or ""),
                status=status,
                kind="assertion",
                severity="blocking",
                blocking=status in {"failed", "error"},
                exception_id=None,
                evidence_ref=assertion.get("evidence_ref"),
                defect_id=None,
                owner=None,
                due=None,
                origin="own",
                message=str(assertion.get("message") or ""),
            )

    for flow_id, result, stage_dir in stages:
        if flow_id != "F4" or stage_dir is None:
            continue
        defects_path = stage_dir / "defects.json"
        if not defects_path.exists():
            continue
        try:
            document = read_json(defects_path)
        except Exception:
            continue
        defects = list(document.get("defects", []) or [])

    return {
        "schema_version": "1.0",
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "module": manifest.get("module"),
        "commit": manifest.get("commit"),
        "generated_from": "stages/*/result.json",
        "findings": findings,
        "defects": defects,
        "inherited_blockers": inherited,
        "summary": {
            "total": len(findings),
            "own": sum(1 for item in findings if item["origin"] == "own"),
            "inherited": len(inherited),
            "failed": sum(1 for item in findings if item["status"] == "failed"),
            "error": sum(1 for item in findings if item["status"] == "error"),
            "unconfirmed": sum(1 for item in findings if item["status"] == "unconfirmed"),
            "not_run": sum(1 for item in findings if item["status"] == "not_run"),
            "blocking": sum(1 for item in findings if item["blocking"]),
            "by_stage": _count_by(findings, "stage"),
            "by_layer": _count_by(findings, "layer", skip_none=True),
        },
    }


def _count_by(items: list[dict[str, Any]], key: str, *, skip_none: bool = False) -> dict[str, int]:
    """按字段计数。"""
    result: dict[str, int] = {}
    for item in items:
        value = item.get(key)
        if value in (None, "") and skip_none:
            value = "未标注"
        result[str(value)] = result.get(str(value), 0) + 1
    return result


def render_findings_markdown(document: dict[str, Any]) -> str:
    """渲染四段式问题台账：分布、阻断项、未取证项、继承阻断。"""
    summary = document.get("summary") or {}
    findings = document.get("findings", []) or []
    lines = [
        "# 全流程问题台账",
        "",
        f"> 变更号：`{document.get('change_id')}`  ",
        f"> 运行号：`{document.get('run_id')}`  ",
        f"> 模块：`{document.get('module')}`  ",
        f"> 提交：`{document.get('commit')}`",
        "",
        "> 本文件由 `tools/qualityflow.py index` 从各阶段 `result.json` 生成，不手工维护。",
        "",
        "## 1. 问题分布",
        "",
        f"共 {summary.get('total', 0)} 条问题：failed {summary.get('failed', 0)} / "
        f"unconfirmed {summary.get('unconfirmed', 0)} / not_run {summary.get('not_run', 0)} / "
        f"error {summary.get('error', 0)}；其中阻断 {summary.get('blocking', 0)} 条。",
        "",
        "| 阶段 | 问题数 |",
        "|---|---|",
    ]
    for stage, count in (summary.get("by_stage") or {}).items():
        lines.append(f"| {stage} {FLOW_LABELS.get(stage, '')} | {count} |")
    if summary.get("by_layer"):
        lines.extend(["", "| 层级 | 问题数 |", "|---|---|"])
        for layer, count in (summary.get("by_layer") or {}).items():
            lines.append(f"| {layer} | {count} |")

    lines.extend(["", "## 2. 阻断项", ""])
    blocking = [item for item in findings if item.get("blocking")]
    if blocking:
        lines.extend(["| 编号 | 阶段 | 检查/断言 | 说明 | 证据 |", "|---|---|---|---|---|"])
        for item in blocking:
            target = item.get("assertion_id") or item.get("check_id") or ""
            lines.append(
                f"| {item['finding_id']} | {item.get('stage')} | {target} | "
                f"{(item.get('title') or item.get('message') or '')[:80]} | {item.get('evidence_ref') or '—'} |"
            )
    else:
        lines.append("无。")

    lines.extend(["", "## 3. 未取证与未执行项", ""])
    gaps = [item for item in findings if item.get("status") in {"unconfirmed", "not_run"}]
    if gaps:
        lines.extend(["| 编号 | 阶段 | 检查/断言 | 状态 | 说明 |", "|---|---|---|---|---|"])
        for item in gaps:
            target = item.get("assertion_id") or item.get("check_id") or ""
            lines.append(
                f"| {item['finding_id']} | {item.get('stage')} | {target} | {item.get('status')} | "
                f"{(item.get('message') or item.get('title') or '')[:90]} |"
            )
    else:
        lines.append("无。")

    lines.extend(["", "## 4. 继承阻断（上游传导，不计入本阶段问题数）", ""])
    inherited = document.get("inherited_blockers") or []
    if inherited:
        for item in inherited:
            lines.append(f"- `{item.get('stage')}` {item.get('message')}")
    else:
        lines.append("无。")

    defects = document.get("defects") or []
    lines.extend(["", "## 5. 已登记缺陷", ""])
    if defects:
        lines.extend(["| 缺陷号 | 级别 | 分类 | 状态 | 标题 |", "|---|---|---|---|---|"])
        for item in defects:
            lines.append(
                f"| {item.get('id')} | {item.get('severity')} | {item.get('classification')} | "
                f"{item.get('status')} | {item.get('title')} |"
            )
    else:
        lines.append("无。")
    return "\n".join(lines) + "\n"


def write_findings(run_dir: Path) -> dict[str, Any]:
    """生成某一运行的问题台账文件。"""
    document = build_findings(run_dir)
    write_json(Path(run_dir) / "findings.json", document)
    write_text(Path(run_dir) / "findings.md", render_findings_markdown(document))
    return document
