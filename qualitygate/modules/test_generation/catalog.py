#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验人工批准的需求测试点目录。

目录是覆盖平台的事实源：先由测试设计人员把需求拆成原子测试点和业务
Oracle，经人工批准后，规划器才能据此生成五类测试请求。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from generators.common import has_code, lines
from suite_common import (
    LAYERS,
    POINT_DISPOSITIONS,
    RISK_LEVELS,
    declared_requirement_ids,
    load_json,
    now_iso,
    resolve_repo,
    source_records,
    write_json,
)


LAYER_CODE_FIELDS = {
    "unit": (("arrange", "act", "assert"),),
    "contract": (("method", "path", "expected_status", "assertions"),),
    "integration": (("arrange", "act", "assert"),),
    "e2e": (("setup", "steps", "assertions"),),
    "resilience": (("arrange", "act", "assert"),),
}


def validate_catalog(catalog: dict[str, Any], repo: Path, *, require_approved: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if str(catalog.get("schema_version") or "") != "1.0":
        raise ValueError("catalog.schema_version 必须为 1.0")
    if require_approved and catalog.get("status") != "approved":
        raise ValueError("测试点目录必须经人工批准：status=approved")
    project = catalog.get("project")
    module = catalog.get("module")
    if not isinstance(project, dict) or not str(project.get("id") or "").strip():
        raise ValueError("project.id 必须提供")
    if not isinstance(module, dict) or not str(module.get("id") or "").strip():
        raise ValueError("module.id 必须提供")

    records = source_records(catalog, repo)
    declared_requirements = declared_requirement_ids(records)
    points = catalog.get("test_points")
    if not isinstance(points, list) or not points:
        raise ValueError("test_points 必须是非空数组")

    seen_points: set[str] = set()
    seen_assertions: set[str] = set()
    automated = manual = blocked = out_of_scope = 0
    for index, point in enumerate(points):
        if not isinstance(point, dict):
            raise ValueError(f"test_points[{index}] 必须是对象")
        point_id = str(point.get("id") or "").strip()
        if not point_id or point_id in seen_points:
            raise ValueError(f"test_points[{index}] 的 id 为空或重复")
        seen_points.add(point_id)
        if not str(point.get("title") or "").strip():
            raise ValueError(f"{point_id} 必须提供 title")
        disposition = str(point.get("disposition") or "automated")
        if disposition not in POINT_DISPOSITIONS:
            raise ValueError(f"{point_id} 的 disposition 非法：{disposition}")
        if str(point.get("risk_level") or "") not in RISK_LEVELS:
            raise ValueError(f"{point_id} 必须指定 P0-P3 risk_level")
        requirement_ids = point.get("requirement_ids")
        if not isinstance(requirement_ids, list) or not requirement_ids:
            raise ValueError(f"{point_id} 必须映射至少一个 requirement_ids")
        if any(not str(item).strip() for item in requirement_ids):
            raise ValueError(f"{point_id}.requirement_ids 不能包含空值")
        missing_requirements = sorted({str(item) for item in requirement_ids} - declared_requirements)
        if missing_requirements:
            raise ValueError(f"{point_id} 引用了 requirement_sources 未声明的需求：{missing_requirements}")
        expected = point.get("expected_results")
        if not isinstance(expected, list) or not expected:
            raise ValueError(f"{point_id} 必须提供至少一个 expected_results 业务 Oracle")
        expected_ids: set[str] = set()
        for oracle in expected:
            if not isinstance(oracle, dict) or not oracle.get("id") or not oracle.get("description"):
                raise ValueError(f"{point_id} 的每个预期结果必须包含 id 和 description")
            oracle_id = str(oracle["id"])
            if oracle_id in seen_assertions:
                raise ValueError(f"断言 Oracle ID 重复：{oracle_id}")
            seen_assertions.add(oracle_id)
            expected_ids.add(oracle_id)

        rationale = str(point.get("rationale") or "").strip()
        if disposition == "automated":
            automated += 1
            _validate_automated_point(point_id, point, expected_ids)
        else:
            if disposition == "manual":
                manual += 1
            elif disposition == "blocked":
                blocked += 1
            else:
                out_of_scope += 1
            if not rationale:
                raise ValueError(f"{point_id} 为 {disposition} 时必须填写 rationale")
            if point.get("recommended_layers") or point.get("verification"):
                raise ValueError(f"{point_id} 非自动化测试点不得配置 recommended_layers/verification")

    summary = {
        "total": len(points),
        "automated": automated,
        "manual_accepted": manual,
        "blocked": blocked,
        "out_of_scope_accepted": out_of_scope,
        "expected_oracles": len(seen_assertions),
    }
    return records, summary


def _validate_automated_point(point_id: str, point: dict[str, Any], expected_ids: set[str]) -> None:
    layers = point.get("recommended_layers")
    verification = point.get("verification")
    if not isinstance(layers, list) or not layers:
        raise ValueError(f"{point_id} 自动化测试点必须指定 recommended_layers")
    if not isinstance(verification, dict):
        raise ValueError(f"{point_id} 自动化测试点必须提供 verification 分层实现")
    seen_layers: set[str] = set()
    covered_oracles: set[str] = set()
    for layer in layers:
        if layer not in LAYERS or layer in seen_layers:
            raise ValueError(f"{point_id} 的测试层非法或重复：{layer}")
        seen_layers.add(layer)
        spec = verification.get(layer)
        if not isinstance(spec, dict):
            raise ValueError(f"{point_id} 缺少 {layer} 层 verification")
        assertion_ids = spec.get("assertion_ids")
        if not isinstance(assertion_ids, list) or not assertion_ids:
            raise ValueError(f"{point_id}.{layer} 必须明确 assertion_ids")
        for assertion_id in assertion_ids:
            if assertion_id not in expected_ids:
                raise ValueError(f"{point_id}.{layer} 引用了未定义断言：{assertion_id}")
            covered_oracles.add(str(assertion_id))
        for group in LAYER_CODE_FIELDS[layer]:
            for field in group:
                if field not in spec:
                    raise ValueError(f"{point_id}.{layer} 缺少字段 {field}")
        for field in ("arrange", "act", "assert", "setup", "steps", "assertions", "request_setup", "request_headers"):
            if field in spec and spec[field] is not None and not has_code(lines(spec[field])):
                raise ValueError(f"{point_id}.{layer}.{field} 不能只有注释或 TODO")
    missing = expected_ids - covered_oracles
    if missing:
        raise ValueError(f"{point_id} 存在未分配到任何测试层的预期结果：{sorted(missing)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="校验需求测试点目录")
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--require-approved", action="store_true")
    parser.add_argument("--output")
    args = parser.parse_args()

    catalog_path = Path(args.catalog).resolve()
    catalog = load_json(catalog_path)
    repo = resolve_repo(args.repo_root)
    records, summary = validate_catalog(catalog, repo, require_approved=args.require_approved)
    result = {"status": "passed", "catalog": str(catalog_path), "validated_at": now_iso(), "summary": summary, "sources": records}
    if args.output:
        write_json(Path(args.output).resolve(), result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
