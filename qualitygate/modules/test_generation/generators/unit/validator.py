"""Unit 请求的框架、profile 和用例契约校验。"""
from __future__ import annotations

from typing import Any

from generators.common import identifier


SUPPORTED_FRAMEWORKS = {"java-junit5", "node-test"}


def validate(request: dict[str, Any]) -> None:
    profile = request.get("profile")
    if not isinstance(profile, dict):
        raise ValueError("profile 必须是对象或通过 --profile 提供")
    framework = str(profile.get("framework") or "")
    if framework not in SUPPORTED_FRAMEWORKS:
        raise ValueError(f"unit 暂支持：{', '.join(sorted(SUPPORTED_FRAMEWORKS))}")
    required_profile = ["output_file", "target_class"] if framework == "java-junit5" else ["output_file", "target_module"]
    missing = [key for key in required_profile if not str(profile.get(key) or "").strip()]
    if missing:
        raise ValueError(f"profile 缺少字段：{', '.join(missing)}")
    cases = request.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases 必须是非空数组；生成器不从需求文字臆造断言")
    ids: set[str] = set()
    methods: set[str] = set()
    for index, case in enumerate(cases, 1):
        if not isinstance(case, dict):
            raise ValueError(f"cases[{index - 1}] 必须是对象")
        case_id = str(case.get("id") or "").strip()
        if not case_id or case_id in ids:
            raise ValueError(f"cases[{index - 1}] 的 id 为空或重复")
        ids.add(case_id)
        req_ids = case.get("requirement_ids")
        if not isinstance(req_ids, list) or not req_ids or not all(str(item).strip() for item in req_ids):
            raise ValueError(f"用例 {case_id} 必须映射至少一个 requirement_ids")
        method_name = identifier(str(case.get("method_name") or f"test_{case_id}"), f"test_{index}")
        if method_name in methods:
            raise ValueError(f"生成的方法名重复：{method_name}")
        methods.add(method_name)
