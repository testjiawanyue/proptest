"""Node 原生 node:test 单元测试渲染器。"""
from __future__ import annotations

import json
from typing import Any

from generators.common import has_code, lines as text_lines, trace_fields


def render(request: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    profile = request["profile"]
    module = str(profile["target_module"])
    result = ["import test from 'node:test';", "import assert from 'node:assert/strict';", f"import * as target from {json.dumps(module)};", "", f"// {profile.get('description') or '生成的单元测试'}"]
    statuses: list[dict[str, Any]] = []
    for case in request["cases"]:
        title = str(case.get("title") or case["id"]).replace("\n", " ")
        arrange = text_lines(case.get("arrange"))
        act = str(case.get("act") or "").splitlines()
        assertions = text_lines(case.get("assert"))
        complete = has_code(arrange) and has_code(act) and has_code(assertions)
        if complete:
            result += ["", f"test({json.dumps(title + ' [' + case['id'] + ']')}, async () => {{", f"  // 需求：{', '.join(str(item) for item in case['requirement_ids'])}"]
            result.extend("  " + item if item else "" for item in arrange)
            result.append("")
            result.extend("  " + item if item else "" for item in act)
            result.append("")
            result.extend("  " + item if item else "" for item in assertions)
            result.append("});")
            status = "generated"
        else:
            result += ["", f"test({json.dumps(title + ' [' + case['id'] + ']')}, {{ skip: '待补齐 Arrange/Act/Assert 后启用' }}, () => {{}});"]
            status = "scaffolded-disabled"
        statuses.append({"id": case["id"], "requirement_ids": case["requirement_ids"], "title": title, "status": status, **trace_fields(case)})
    result.append("")
    return "\n".join(result), statuses
