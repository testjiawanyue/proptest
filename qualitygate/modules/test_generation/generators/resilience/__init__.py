"""生成带安全前置条件的 Node 韧性测试骨架。"""
from __future__ import annotations

import json
from typing import Any

from generators.common import has_code, lines, trace_fields


class ResilienceGenerator:
    generation_type = "resilience"

    def validate(self, request: dict[str, Any]) -> None:
        profile = request.get("profile")
        if not isinstance(profile, dict) or profile.get("framework") != "node-test":
            raise ValueError("resilience profile.framework 必须为 node-test")
        if not profile.get("output_file"):
            raise ValueError("resilience profile 必须提供 output_file")
        safety = profile.get("safety")
        if not isinstance(safety, dict):
            raise ValueError("resilience profile.safety 必须声明 environment、production、data_isolated 和 cleanup")
        if safety.get("production") is True:
            raise ValueError("拒绝生成面向生产环境的韧性测试")
        _validate_cases(request.get("cases"))

    def render(self, request: dict[str, Any]):
        profile = request["profile"]
        safety = profile["safety"]
        safe = bool(safety.get("environment")) and safety.get("production") is False and safety.get("data_isolated") is True and has_code(safety.get("cleanup"))
        output = ["import test from 'node:test';", "import assert from 'node:assert/strict';", ""]
        statuses = []
        for index, case in enumerate(request["cases"], 1):
            setup = lines(case.get("arrange")) if case.get("arrange") is not None else []
            act = lines(case.get("act")) if case.get("act") is not None else []
            assertions = lines(case.get("assert")) if case.get("assert") is not None else []
            missing = [label for label, value in (("arrange", setup), ("act", act), ("final-state assertions", assertions)) if not has_code(value)]
            if not safe:
                missing.append("verified non-production isolation and cleanup safety")
            title = str(case.get("title") or case["id"])
            if missing:
                output += [f"test.skip({json.dumps(title + ' [待补充: ' + ', '.join(missing) + ']')}, async () => {{", "  // TODO: 明确非生产目标、数据隔离、清理以及最终状态 Oracle。", "});", ""]
                status = "scaffolded-disabled"
            else:
                output += [f"test({json.dumps(title)}, async (t) => {{"]
                output += ["  try {"]
                output += [f"    {line}" for line in setup]
                output += [f"    {line}" for line in act]
                output += [f"    {line}" for line in assertions]
                output += ["  } finally {"]
                output += [f"    {line}" for line in lines(safety['cleanup'])]
                output += ["  }", "});", ""]
                status = "generated"
            statuses.append({"id": str(case["id"]), "requirement_ids": case["requirement_ids"], "title": title, "status": status, "index": index, **trace_fields(case)})
        return "\n".join(output), statuses


def _validate_cases(cases: Any) -> None:
    if not isinstance(cases, list) or not cases:
        raise ValueError("resilience cases 必须为非空数组")
    seen: set[str] = set()
    for index, case in enumerate(cases):
        if not isinstance(case, dict) or not case.get("id") or case["id"] in seen or not isinstance(case.get("requirement_ids"), list) or not case["requirement_ids"]:
            raise ValueError(f"cases[{index}] 必须提供唯一 id 和非空 requirement_ids")
        seen.add(case["id"])


GENERATOR = ResilienceGenerator()
