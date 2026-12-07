#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根据已批准测试点目录生成五类测试请求和覆盖矩阵。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from catalog import validate_catalog
from generators import generator_for
from generators.common import has_code, lines
from suite_common import LAYERS, load_json, now_iso, resolve_repo, sha256, write_json


FRAMEWORKS = {
    "unit": {"java-junit5", "node-test"},
    "contract": {"node-test-fetch"},
    "integration": {"java-spring-junit5"},
    "e2e": {"playwright-test"},
    "resilience": {"node-test"},
}
LAYER_CASE_PREFIX = {"unit": "UT", "contract": "CT", "integration": "IT", "e2e": "E2E", "resilience": "R"}


def plan(catalog_path: Path, suite_path: Path, repo: Path, out_dir: Path, *, force: bool = False) -> dict[str, Any]:
    catalog = load_json(catalog_path)
    suite = load_json(suite_path)
    records, catalog_summary = validate_catalog(catalog, repo, require_approved=True)
    layer_profiles = _validate_suite_profile(suite)
    out_dir.mkdir(parents=True, exist_ok=True)

    base_request = {
        "project": suite.get("project") or catalog.get("project"),
        "module": catalog.get("module"),
        "requirement_sources": catalog.get("requirement_sources", []),
        "implementation_sources": catalog.get("implementation_sources", []),
        "existing_test_sources": catalog.get("existing_test_sources", []),
        "project_conventions": catalog.get("project_conventions", []),
        "source_roots": catalog.get("source_roots", []),
    }
    requests: dict[str, dict[str, Any]] = {}
    assignments: dict[str, dict[str, Any]] = {}
    seen_case_ids: set[str] = set()

    for point in catalog["test_points"]:
        if point.get("disposition", "automated") != "automated":
            continue
        point_id = str(point["id"])
        assignments[point_id] = {
            "id": point_id,
            "title": point.get("title"),
            "risk_level": point.get("risk_level"),
            "requirement_ids": point.get("requirement_ids", []),
            "expected_result_ids": [str(item["id"]) for item in point.get("expected_results", [])],
            "disposition": "automated",
            "layers": {},
        }
        for layer in point["recommended_layers"]:
            if layer not in layer_profiles:
                raise ValueError(f"suite profile 缺少测试层配置：{layer}")
            spec = point["verification"][layer]
            _validate_assertion_snippets(layer, layer_profiles[layer], spec)
            if layer not in requests:
                requests[layer] = {**base_request, "profile": layer_profiles[layer], "cases": []}
            case_id = str(spec.get("case_id") or f"{LAYER_CASE_PREFIX[layer]}-{point_id}")
            if case_id in seen_case_ids:
                raise ValueError(f"生成的用例 ID 重复：{case_id}")
            seen_case_ids.add(case_id)
            case = {key: value for key, value in spec.items() if key not in {"case_id"}}
            case.update({
                "id": case_id,
                "requirement_ids": point.get("requirement_ids", []),
                "test_point_ids": [point_id],
                "assertion_ids": list(spec.get("assertion_ids", [])),
                "title": str(spec.get("title") or point.get("title") or point_id),
            })
            requests[layer]["cases"].append(case)
            output_file = str(layer_profiles[layer]["output_file"])
            report_path = _default_report_path(repo / output_file)
            assignments[point_id]["layers"][layer] = {
                "case_id": case_id,
                "assertion_ids": list(spec.get("assertion_ids", [])),
                "request_file": str(out_dir / f"{layer}.request.json"),
                "output_file": str(repo / output_file),
                "report_file": str(report_path),
                "test_depth": layer_profiles[layer].get("test_depth"),
            }

    non_automated = [
        {
            "id": point["id"],
            "title": point.get("title"),
            "risk_level": point.get("risk_level"),
            "requirement_ids": point.get("requirement_ids", []),
            "disposition": point["disposition"],
            "rationale": point.get("rationale"),
        }
        for point in catalog["test_points"] if point.get("disposition", "automated") != "automated"
    ]

    written_requests: dict[str, dict[str, str]] = {}
    planned_files = [out_dir / "coverage-matrix.json", out_dir / "suite-manifest.json"]
    for layer in LAYERS:
        if layer in requests:
            planned_files.append(out_dir / f"{layer}.request.json")
    existing = [str(path) for path in planned_files if path.exists()]
    if existing and not force:
        raise FileExistsError("以下规划产物已存在；确认覆盖请加 --force：" + ", ".join(existing))

    for layer, request in requests.items():
        path = out_dir / f"{layer}.request.json"
        write_json(path, request)
        output_file = str(request["profile"]["output_file"])
        written_requests[layer] = {
            "request_file": str(path),
            "request_sha256": sha256(path),
            "output_file": str(repo / output_file),
            "report_file": str(_default_report_path(repo / output_file)),
        }

    matrix = {
        "schema_version": "1.0",
        "generated_at": now_iso(),
        "project": base_request["project"],
        "module": base_request["module"],
        "catalog_file": str(catalog_path),
        "catalog_sha256": sha256(catalog_path),
        "suite_profile_file": str(suite_path),
        "suite_profile_sha256": sha256(suite_path),
        "repo_root": str(repo),
        "sources": records,
        "summary": {**catalog_summary, "layers_with_requests": len(written_requests)},
        "requests": written_requests,
        "test_points": list(assignments.values()) + non_automated,
    }
    manifest = {
        "schema_version": "1.0",
        "generated_at": now_iso(),
        "repo_root": str(repo),
        "coverage_matrix": str(out_dir / "coverage-matrix.json"),
        "requests": [
            {"layer": layer, "request_file": written_requests[layer]["request_file"], "output_file": written_requests[layer]["output_file"], "report_file": written_requests[layer]["report_file"]}
            for layer in LAYERS if layer in written_requests
        ],
    }
    write_json(out_dir / "coverage-matrix.json", matrix)
    write_json(out_dir / "suite-manifest.json", manifest)
    return {"matrix": matrix, "manifest": manifest, "out_dir": str(out_dir)}


def _validate_suite_profile(suite: dict[str, Any]) -> dict[str, dict[str, Any]]:
    layers = suite.get("layers")
    if not isinstance(layers, dict) or not layers:
        raise ValueError("suite profile 必须包含非空 layers")
    result: dict[str, dict[str, Any]] = {}
    output_files: set[str] = set()
    for layer, config in layers.items():
        if layer not in LAYERS:
            raise ValueError(f"未知测试层：{layer}")
        if not isinstance(config, dict) or not isinstance(config.get("profile"), dict):
            raise ValueError(f"layers.{layer} 必须包含 profile 对象")
        profile = config["profile"]
        if config.get("test_depth"):
            if not isinstance(config["test_depth"], str) or not config["test_depth"].strip():
                raise ValueError(f"layers.{layer}.test_depth 必须是非空字符串")
            profile = {**profile, "test_depth": config["test_depth"]}
        if not profile.get("output_file"):
            raise ValueError(f"layers.{layer}.profile.output_file 必须提供")
        if str(profile.get("framework")) not in FRAMEWORKS[layer]:
            raise ValueError(f"layers.{layer}.profile.framework 必须是：{sorted(FRAMEWORKS[layer])}")
        output_path = Path(str(profile["output_file"]))
        if output_path.is_absolute() or ".." in output_path.parts:
            raise ValueError(f"{layer} output_file 必须是仓库内相对路径")
        output_posix = output_path.as_posix()
        if output_posix in output_files:
            raise ValueError(f"{layer} output_file 与其他测试层冲突：{output_posix}")
        output_files.add(output_posix)
        generator_for(layer).validate({
            "project": {"id": "profile-probe"},
            "profile": profile,
            "requirement_sources": [],
            "implementation_sources": [],
            "cases": [{"id": f"__PROFILE_PROBE_{layer.upper()}__", "requirement_ids": ["__PROFILE_PROBE__"]}],
        })
        if layer == "resilience":
            safety = profile.get("safety")
            if (
                not isinstance(safety, dict)
                or not str(safety.get("environment") or "").strip()
                or safety.get("production") is not False
                or safety.get("data_isolated") is not True
                or not has_code(safety.get("cleanup"))
            ):
                raise ValueError("resilience profile.safety 必须声明非生产环境、数据隔离和真实清理代码")
        result[layer] = profile
    return result


def _executable_text(value: Any) -> str:
    return "\n".join(line.strip() for line in lines(value) if has_code([line])).lower()


def _validate_assertion_snippets(layer: str, profile: dict[str, Any], spec: dict[str, Any]) -> None:
    """防止普通操作步骤被误标为业务 Oracle 断言。"""
    framework = str(profile.get("framework") or "")
    if layer == "contract":
        method = str(spec.get("method") or "").upper()
        path = str(spec.get("path") or "")
        status = spec.get("expected_status")
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
            raise ValueError(f"契约用例 {spec.get('case_id', '(未命名用例)')} 的 HTTP 方法非法")
        if not path.startswith("/"):
            raise ValueError(f"契约用例 {spec.get('case_id', '(未命名用例)')} 的 path 必须以 / 开头")
        if not isinstance(status, int) or not 100 <= status <= 599:
            raise ValueError(f"契约用例 {spec.get('case_id', '(未命名用例)')} 的 expected_status 必须是 100-599 的整数")
    if layer == "unit":
        field = "assert"
        patterns = ("assert", "verify(") if framework == "java-junit5" else ("assert.",)
    elif layer == "contract":
        field = "assertions"
        patterns = ("assert.",)
    elif layer == "integration":
        field = "assert"
        patterns = ("assert", "verify(")
    elif layer == "e2e":
        field = "assertions"
        patterns = ("expect(",)
    elif layer == "resilience":
        field = "assert"
        patterns = ("assert.",)
    else:
        raise ValueError(f"未知测试层：{layer}")
    text = _executable_text(spec.get(field))
    if not any(pattern in text for pattern in patterns):
        raise ValueError(f"{layer}.{spec.get('case_id', '(未命名用例)')}.{field} 必须包含真实断言调用")


def _default_report_path(output_path: Path) -> Path:
    return output_path.with_suffix(output_path.suffix + ".generation.json")


def main() -> int:
    parser = argparse.ArgumentParser(description="从需求测试点目录规划五类测试请求")
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--suite-profile", required=True)
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    result = plan(Path(args.catalog).resolve(), Path(args.suite_profile).resolve(), resolve_repo(args.repo_root), Path(args.out_dir).resolve(), force=args.force)
    print(f"[已规划] {result['out_dir']}")
    print(f"[覆盖矩阵] {Path(result['matrix']['catalog_file']).name} -> coverage-matrix.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
