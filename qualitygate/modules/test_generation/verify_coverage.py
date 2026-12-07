#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按需求测试点目录核对生成、执行证据和断言覆盖。"""
from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from catalog import validate_catalog
from suite_common import LAYERS, load_json, now_iso, resolve_repo, sha256, write_json


PASS = "passed"
FAIL = "failed"
NOT_EXECUTED = "not-executed"
BLOCKED = "blocked"


def verify(catalog_path: Path, matrix_path: Path, repo: Path, out_dir: Path, evidence_path: Path | None = None, junit_paths: list[Path] | None = None, *, require_execution: bool = False) -> dict[str, Any]:
    catalog = load_json(catalog_path)
    matrix = load_json(matrix_path)
    matrix_repo = Path(str(matrix.get("repo_root") or "")).resolve()
    if matrix_repo != repo.resolve():
        raise ValueError(f"coverage-matrix 属于仓库 {matrix_repo}，不能用 {repo.resolve()} 验证")
    source_summary, catalog_summary = validate_catalog(catalog, repo, require_approved=True)
    if matrix.get("catalog_sha256") and sha256(catalog_path) != matrix["catalog_sha256"]:
        raise ValueError("catalog 在覆盖矩阵生成后发生变化，请重新批准目录并规划")
    suite_profile_file = matrix.get("suite_profile_file")
    if not suite_profile_file or sha256(Path(str(suite_profile_file))) != matrix.get("suite_profile_sha256"):
        raise ValueError("suite profile 在覆盖矩阵生成后发生变化，请重新规划")
    if matrix.get("sources") != source_summary:
        raise ValueError("需求或实现来源在覆盖矩阵生成后发生变化，请重新规划")
    catalog_points = {str(item["id"]): item for item in catalog["test_points"]}
    matrix_points = {str(item["id"]): item for item in matrix.get("test_points", [])}
    if set(catalog_points) != set(matrix_points):
        raise ValueError("coverage-matrix 与 catalog 的测试点集合不一致")

    explicit_evidence = _load_execution_evidence(evidence_path)
    junit_evidence = _load_junit_results(junit_paths or [])
    duplicate_evidence = sorted(set(explicit_evidence) & set(junit_evidence))
    if duplicate_evidence:
        raise ValueError(f"同一用例同时出现在 execution-evidence 和 JUnit XML 中，请只保留一个证据入口：{duplicate_evidence}")
    evidence_results = {**explicit_evidence, **junit_evidence}
    layer_results: list[dict[str, Any]] = []
    point_results: list[dict[str, Any]] = []

    generation_complete = True
    execution_complete = True
    has_failure = False

    for point_id, point in catalog_points.items():
        disposition = point.get("disposition", "automated")
        if disposition != "automated":
            point_results.append({
                "id": point_id,
                "title": point.get("title"),
                "risk_level": point.get("risk_level"),
                "requirement_ids": point.get("requirement_ids", []),
                "disposition": disposition,
                "status": disposition,
                "rationale": point.get("rationale"),
                "layers": [],
            })
            continue

        matrix_point = matrix_points[point_id]
        point_layers: list[dict[str, Any]] = []
        covered_oracles: set[str] = set()
        point_status = PASS
        recommended_layers = list(point.get("recommended_layers", []))
        matrix_layers = (matrix_point.get("layers") or {})
        if set(matrix_layers) != set(recommended_layers):
            missing = sorted(set(recommended_layers) - set(matrix_layers))
            extra = sorted(set(matrix_layers) - set(recommended_layers))
            raise ValueError(f"{point_id} 的层级分配与 catalog 不一致，缺少：{missing}，多余：{extra}")
        for layer in recommended_layers:
            assignment = (matrix_point.get("layers") or {}).get(layer)
            if not assignment:
                point_status = BLOCKED
                generation_complete = False
                point_layers.append({"layer": layer, "status": BLOCKED, "reason": "覆盖矩阵缺少该层分配"})
                continue
            layer_result = _verify_layer_assignment(layer, assignment, point_id, evidence_results, repo, evidence_path, source_summary)
            point_layers.append(layer_result)
            layer_results.append({"test_point_id": point_id, **layer_result})
            if layer_result["status"] == BLOCKED or layer_result["status"] == FAIL:
                generation_complete = False
                point_status = FAIL
            elif layer_result["status"] != PASS:
                execution_complete = False
                if point_status == PASS:
                    point_status = NOT_EXECUTED
            if layer_result["status"] == PASS:
                covered_oracles.update(str(item) for item in assignment.get("assertion_ids", []))
        expected_oracles = {str(item["id"]) for item in point.get("expected_results", [])}
        missing_oracles = sorted(expected_oracles - covered_oracles)
        if missing_oracles and point_status == PASS:
            point_status = NOT_EXECUTED
            execution_complete = False
        point_results.append({
            "id": point_id,
            "title": point.get("title"),
            "risk_level": point.get("risk_level"),
            "requirement_ids": point.get("requirement_ids", []),
            "disposition": "automated",
            "status": point_status,
            "missing_oracles": missing_oracles,
            "expected_results": [{"id": str(item["id"]), "description": item["description"]} for item in point.get("expected_results", [])],
            "layers": point_layers,
        })

    non_auto = [item for item in point_results if item["disposition"] != "automated"]
    if any(item["status"] == "blocked" for item in non_auto):
        has_failure = True
    if not generation_complete or has_failure:
        verdict = BLOCKED
    elif not execution_complete:
        verdict = NOT_EXECUTED
    else:
        verdict = PASS

    report = {
        "schema_version": "1.0",
        "generated_at": now_iso(),
        "verdict": verdict,
        "repo_root": str(repo),
        "catalog_file": str(catalog_path),
        "matrix_file": str(matrix_path),
        "evidence_file": str(evidence_path) if evidence_path else None,
        "summary": {
            **catalog_summary,
            "generation_complete": generation_complete,
            "execution_complete": execution_complete,
            "automated_passed": sum(item["status"] == PASS for item in point_results if item["disposition"] == "automated"),
            "automated_not_executed": sum(item["status"] == NOT_EXECUTED for item in point_results if item["disposition"] == "automated"),
            "automated_failed_or_blocked": sum(item["status"] in {FAIL, BLOCKED} for item in point_results if item["disposition"] == "automated"),
            "evidence_results": len(evidence_results),
        },
        "test_points": point_results,
        "layer_assignments": layer_results,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(out_dir / "requirement-coverage.json", report)
    write_json(out_dir / "uncovered-points.json", {"generated_at": report["generated_at"], "test_points": [item for item in point_results if item["status"] != PASS]})
    (out_dir / "requirement-coverage.md").write_text(_render_markdown(report), encoding="utf-8")
    return report


def _verify_layer_assignment(
    layer: str,
    assignment: dict[str, Any],
    point_id: str,
    evidence: dict[tuple[str, str], dict[str, Any]],
    repo: Path,
    evidence_path: Path | None,
    expected_sources: list[dict[str, Any]],
) -> dict[str, Any]:
    case_id = str(assignment.get("case_id") or "")
    base = {
        "layer": layer,
        "case_id": case_id,
        "test_point_id": point_id,
        "test_depth": assignment.get("test_depth"),
        "assertion_ids": assignment.get("assertion_ids", []),
        "request_file": assignment.get("request_file"),
        "output_file": assignment.get("output_file"),
        "report_file": assignment.get("report_file"),
    }
    request_path = Path(str(assignment.get("request_file")))
    report_path = Path(str(assignment.get("report_file") or assignment.get("report_file")))
    output_path = Path(str(assignment.get("output_file")))
    if not request_path.is_file() or not report_path.is_file() or not output_path.is_file():
        return {**base, "status": BLOCKED, "reason": "请求、生成记录或测试文件缺失"}
    request = load_json(request_path)
    generation = load_json(report_path)
    case = next((item for item in request.get("cases", []) if str(item.get("id")) == case_id), None)
    generated_case = next((item for item in generation.get("cases", []) if str(item.get("id")) == case_id), None)
    if case is None or generated_case is None:
        return {**base, "status": BLOCKED, "reason": "用例未写入请求或生成记录"}
    if generation.get("request_sha256") and generation["request_sha256"] != sha256(request_path):
        return {**base, "status": BLOCKED, "reason": "请求文件在生成后发生变化，请重新生成测试"}
    if point_id not in [str(item) for item in case.get("test_point_ids", [])]:
        return {**base, "status": BLOCKED, "reason": "用例未映射到对应测试点"}
    expected_assertions = {str(item) for item in assignment.get("assertion_ids", [])}
    if {str(item) for item in case.get("assertion_ids", [])} != expected_assertions:
        return {**base, "status": BLOCKED, "reason": "请求用例的 assertion_ids 与覆盖矩阵不一致"}
    if {str(item) for item in generated_case.get("test_point_ids", [])} != {point_id}:
        return {**base, "status": BLOCKED, "reason": "生成记录的 test_point_ids 与覆盖矩阵不一致"}
    if {str(item) for item in generated_case.get("assertion_ids", [])} != expected_assertions:
        return {**base, "status": BLOCKED, "reason": "生成记录的 assertion_ids 与覆盖矩阵不一致"}
    if generated_case.get("status") != "generated":
        return {**base, "status": BLOCKED, "reason": f"生成状态为 {generated_case.get('status')}"}
    if _source_fingerprints(generation.get("sources", [])) != _source_fingerprints(expected_sources):
        return {**base, "status": BLOCKED, "reason": "生成记录使用的需求/实现来源与覆盖矩阵不一致"}
    if sha256(output_path) != generation.get("output_sha256"):
        return {**base, "status": BLOCKED, "reason": "测试文件在生成后发生变化，生成记录已过期"}

    execution = evidence.get((layer, case_id))
    if not execution:
        return {**base, "status": NOT_EXECUTED, "reason": "缺少执行证据", "report_file": str(report_path), "output_file": str(output_path)}
    status = str(execution.get("status") or "").lower()
    if status != PASS:
        return {**base, "status": FAIL, "reason": f"执行状态为 {status}", "execution": _safe_evidence(execution)}
    if execution.get("evidence_provider") != "junit":
        if {str(item) for item in execution.get("test_point_ids", [])} != {point_id}:
            return {**base, "status": BLOCKED, "reason": "执行证据未准确映射到当前测试点"}
        if {str(item) for item in execution.get("assertion_ids", [])} != expected_assertions:
            return {**base, "status": BLOCKED, "reason": "执行证据未覆盖该用例声明的全部 Oracle"}
        artifact_error = _verify_evidence_artifacts(execution, repo, evidence_path)
        if artifact_error:
            return {**base, "status": BLOCKED, "reason": artifact_error}
    return {**base, "status": PASS, "evidence": _safe_evidence(execution), "report_file": str(report_path), "output_file": str(output_path)}


def _safe_evidence(item: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in item.items() if key not in {"layer", "case_id", "test_point_ids", "_evidence_file"}}


def _source_fingerprints(sources: list[dict[str, Any]]) -> set[tuple[str, str, str]]:
    return {
        (str(item.get("category") or ""), str(item.get("path") or ""), str(item.get("sha256") or ""))
        for item in sources
    }


def _verify_evidence_artifacts(execution: dict[str, Any], repo: Path, evidence_path: Path | None) -> str | None:
    artifacts = execution.get("evidence")
    if not isinstance(artifacts, list) or not artifacts:
        return "执行通过但缺少可核验证据文件；JUnit XML 可改用 --junit 传入"
    for artifact in artifacts:
        if not isinstance(artifact, dict) or not artifact.get("kind") or not artifact.get("path"):
            return "执行证据必须包含 kind 和 path"
        raw_path = str(artifact["path"])
        if raw_path.startswith(("http://", "https://")):
            continue
        path = Path(raw_path)
        candidates = []
        if path.is_absolute():
            candidates.append(path)
        if evidence_path is not None:
            candidates.append(evidence_path.parent / path)
        candidates.append(repo / path)
        if not any(candidate.is_file() for candidate in candidates):
            return f"执行证据文件不存在：{raw_path}"
    return None


def _load_execution_evidence(path: Path | None) -> dict[tuple[str, str], dict[str, Any]]:
    if path is None:
        return {}
    data = load_json(path)
    if data.get("schema_version") != "1.0" or not isinstance(data.get("results"), list):
        raise ValueError("执行证据必须是 schema_version=1.0 且包含 results 数组")
    result: dict[tuple[str, str], dict[str, Any]] = {}
    for item in data["results"]:
        layer = str(item.get("layer") or "")
        case_id = str(item.get("case_id") or "")
        if layer not in LAYERS or not case_id:
            raise ValueError(f"执行证据缺少 layer/case_id：{item}")
        if str(item.get("status") or "").lower() not in {PASS, FAIL, "skipped", "error"}:
            raise ValueError(f"执行证据状态非法：{case_id}")
        key = (layer, case_id)
        if key in result:
            raise ValueError(f"执行证据存在重复用例结果：{layer}/{case_id}")
        item["_evidence_file"] = path
        result[key] = item
    return result


def _load_junit_results(paths: list[Path]) -> dict[tuple[str, str], dict[str, Any]]:
    result: dict[tuple[str, str], dict[str, Any]] = {}
    for pattern in paths:
        files = list(pattern.parent.glob(pattern.name)) if any(char in pattern.name for char in "*?[") else [pattern]
        for file in files:
            if not file.is_file():
                continue
            root = ET.parse(file).getroot()
            for case in root.iter("testcase"):
                classname = str(case.attrib.get("classname", ""))
                name = str(case.attrib.get("name", ""))
                full_name = f"{classname}.{name}".strip(".")
                layer = _guess_layer(file, full_name)
                case_id = _guess_case_id(full_name)
                if not layer or not case_id:
                    continue
                status = PASS
                if case.find("failure") is not None or case.find("error") is not None:
                    status = FAIL
                elif case.find("skipped") is not None:
                    status = "skipped"
                key = (layer, case_id)
                if key in result:
                    raise ValueError(f"JUnit XML 存在重复用例结果：{layer}/{case_id}")
                result[(layer, case_id)] = {
                    "layer": layer,
                    "case_id": case_id,
                    "status": status,
                    "evidence_provider": "junit",
                    "evidence": [{"kind": "junit", "path": str(file), "name": full_name}],
                }
    return result


def _guess_layer(file: Path, name: str) -> str | None:
    case_id = _guess_case_id(name)
    if case_id:
        prefix = case_id.split("-", 1)[0].upper()
        mapping = {"UT": "unit", "CT": "contract", "IT": "integration", "E2E": "e2e", "R": "resilience"}
        if prefix in mapping:
            return mapping[prefix]
    text = str(file).lower()
    for layer in ("e2e", "resilience", "contract", "integration"):
        if layer in text:
            return layer
    if "unit" in text:
        return "unit"
    return None


def _guess_case_id(name: str) -> str | None:
    normalized = name.replace("_", "-").replace(".", "-")
    match = re.search(r"(?:^|[^A-Z0-9])(UT|CT|IT|E2E|R)(-[A-Z0-9]+)+", normalized)
    if not match:
        return None
    token = match.group(0).lstrip("-")
    return token


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# 需求测试点覆盖报告",
        "",
        f"- 结论：`{report['verdict']}`",
        f"- 生成完整性：{report['summary']['generation_complete']}",
        f"- 执行完整性：{report['summary']['execution_complete']}",
        f"- 自动化测试点：通过 {report['summary']['automated_passed']} / 未执行 {report['summary']['automated_not_executed']} / 失败或阻断 {report['summary']['automated_failed_or_blocked']}",
        f"- 人工验收：{report['summary']['manual_accepted']}；阻塞：{report['summary']['blocked']}；范围外：{report['summary']['out_of_scope_accepted']}",
        f"- 业务 Oracle 总数：{report['summary']['expected_oracles']}",
        "",
        "## 测试点总览",
        "",
        "| 测试点 | 标题 | 需求 | 风险 | 处置 | 状态 | 层级结果 |",
        "|---|---|---|---|---|---|---|",
    ]
    for point in report["test_points"]:
        layer_text = ", ".join(
            f"{item['layer']}"
            + (f"[{item['test_depth']}]" if item.get("test_depth") else "")
            + f":{item['status']}"
            for item in point.get("layers", [])
        ) or "—"
        requirements = ", ".join(point.get("requirement_ids", []))
        title = str(point.get("title") or "").replace("|", "\\|")
        lines.append(f"| {point['id']} | {title} | {requirements} | {point.get('risk_level') or '—'} | {point['disposition']} | {point['status']} | {layer_text} |")

    lines += ["", "## 测试点详情", ""]
    for point in report["test_points"]:
        lines.append(f"### {point['id']}：{point.get('title') or '—'}")
        lines.append(f"- 需求：{', '.join(point.get('requirement_ids', [])) or '—'}")
        lines.append(f"- 风险：{point.get('risk_level') or '—'}；处置：{point['disposition']}；状态：`{point['status']}`")
        if point.get("rationale"):
            lines.append(f"- 非自动化说明：{point['rationale']}")
        if point.get("expected_results"):
            lines.append("- 业务 Oracle：")
            for oracle in point["expected_results"]:
                lines.append(f"  - `{oracle['id']}`：{oracle['description']}")
        for layer in point.get("layers", []):
            depth = f"（深度：{layer['test_depth']}）" if layer.get("test_depth") else ""
            lines.append(f"- {layer['layer']}{depth} / `{layer['case_id']}`：`{layer['status']}`")
            if layer.get("output_file"):
                lines.append(f"  - 测试文件：{layer['output_file']}")
            if layer.get("reason"):
                lines.append(f"  - 原因：{layer['reason']}")
            for assertion_id in layer.get("assertion_ids", []):
                lines.append(f"  - 覆盖 Oracle：`{assertion_id}`")
            for artifact in (layer.get("evidence") or {}).get("evidence", []):
                lines.append(f"  - 证据：`{artifact.get('kind')}` {artifact.get('path')}")
        lines.append("")

    lines += ["## 未通过、阻断或需人工关注项", ""]
    gaps = [point for point in report["test_points"] if point["status"] != PASS or point["disposition"] != "automated"]
    if not gaps:
        lines.append("无。")
    for point in gaps:
        lines.append(f"### {point['id']}")
        lines.append(f"- 状态：{point['status']}")
        lines.append(f"- 处置：{point['disposition']}")
        if point.get("rationale"):
            lines.append(f"- 说明：{point['rationale']}")
        if point.get("missing_oracles"):
            lines.append(f"- 缺少 Oracle 证据：{', '.join(point['missing_oracles'])}")
        for layer in point.get("layers", []):
            if layer["status"] != PASS:
                lines.append(f"- {layer['layer']} / {layer['case_id']}：{layer.get('reason', layer['status'])}")
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="汇总需求测试点生成与执行覆盖")
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--matrix", required=True)
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--evidence")
    parser.add_argument("--junit", action="append", default=[])
    parser.add_argument("--require-execution", action="store_true")
    args = parser.parse_args()
    report = verify(
        Path(args.catalog).resolve(),
        Path(args.matrix).resolve(),
        resolve_repo(args.repo_root),
        Path(args.out_dir).resolve(),
        Path(args.evidence).resolve() if args.evidence else None,
        [Path(item).resolve() for item in args.junit],
        require_execution=args.require_execution,
    )
    print(f"[覆盖结论] {report['verdict']}")
    print(f"[报告] {Path(args.out_dir).resolve() / 'requirement-coverage.md'}")
    return 1 if args.require_execution and report["verdict"] != PASS else 0


if __name__ == "__main__":
    raise SystemExit(main())
