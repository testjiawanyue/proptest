# -*- coding: utf-8 -*-
"""F4 测试清单校验与风险层级映射。"""
from __future__ import annotations

from typing import Any

from .f4_common import LAYER_IDS

SUPPORTED_RUNNERS = {
    "maven-junit",
    "node-test",
    "pytest-playwright",
    "tsx-runtime",
    "api-contract",
    "mysql-readonly",
    "file-inspection",
    "qualityflow-artifact",
    "manual",
}
SUPPORTED_EVIDENCE = {"ui", "api", "db", "file", "permission", "concurrency", "junit", "node-test", "manual"}


def expected_layers(profile: dict[str, Any], risk_level: str) -> list[str]:
    """返回风险等级要求的验证层级。"""
    mapping = profile.get("risk_layers", {}) or {}
    values = mapping.get(risk_level)
    if not isinstance(values, list) or not values:
        return []
    return [str(item) for item in values]


def validate_test_manifest(document: dict[str, Any] | None, *, module: str, profile: dict[str, Any]) -> list[str]:
    """校验测试清单结构；清单只是配置目录，不构成执行证据。"""
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["测试清单不存在或顶层不是对象"]
    if document.get("version") not in {"1.0", 1}:
        errors.append("测试清单 version 必须为 1.0")
    if document.get("module") != module:
        errors.append("测试清单 module 与运行模块不一致")
    cases = document.get("cases")
    if not isinstance(cases, list) or not cases:
        return errors + ["测试清单 cases 必须是非空数组"]
    seen: set[str] = set()
    source_checks = profile.get("source_checks", {}) or {}
    required_sources = {str(value) for value in source_checks.values()}
    covered_sources: set[str] = set()
    for index, item in enumerate(cases):
        label = f"cases[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{label} 不是对象")
            continue
        case_id = str(item.get("case_id") or "").strip()
        if not case_id:
            errors.append(f"{label} 缺少 case_id")
        elif case_id in seen:
            errors.append(f"case_id 重复：{case_id}")
        seen.add(case_id)
        if item.get("layer") not in LAYER_IDS:
            errors.append(f"{case_id or label} layer 非法：{item.get('layer')}")
        if item.get("runner") not in SUPPORTED_RUNNERS:
            errors.append(f"{case_id or label} runner 非法：{item.get('runner')}")
        evidence = item.get("required_evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append(f"{case_id or label} 缺少 required_evidence")
            evidence = []
        unknown = [str(value) for value in evidence if str(value) not in SUPPORTED_EVIDENCE]
        if unknown:
            errors.append(f"{case_id or label} 含未知证据类型：{', '.join(unknown)}")
        covered_sources.update(str(value) for value in evidence)
        if not isinstance(item.get("enabled", True), bool):
            errors.append(f"{case_id or label} enabled 必须是布尔值")
    missing_sources = sorted(required_sources - covered_sources)
    if missing_sources:
        errors.append(f"测试清单未覆盖配置要求的证据源：{', '.join(missing_sources)}")
    configured_layers = {
        str(item.get("layer"))
        for item in cases
        if isinstance(item, dict) and item.get("enabled", True) is not False
    }
    required_layers = {
        str(layer)
        for layers in (profile.get("risk_layers", {}) or {}).values()
        if isinstance(layers, list)
        for layer in layers
    }
    missing_layers = sorted(required_layers - configured_layers)
    if missing_layers:
        errors.append(f"测试清单未覆盖风险映射要求层级：{', '.join(missing_layers)}")
    return errors
