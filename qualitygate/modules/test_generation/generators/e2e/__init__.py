"""生成 Playwright Test 端到端流程骨架。"""
from __future__ import annotations

import json
import re
from typing import Any

from generators.common import has_code, lines, trace_fields


class E2EGenerator:
    generation_type = "e2e"

    def validate(self, request: dict[str, Any]) -> None:
        profile = request.get("profile")
        if not isinstance(profile, dict) or profile.get("framework") != "playwright-test":
            raise ValueError("e2e profile.framework 必须为 playwright-test")
        missing = [key for key in ("output_file", "base_url") if not str(profile.get(key) or "").strip()]
        if missing:
            raise ValueError(f"e2e profile 缺少字段：{', '.join(missing)}")
        _validate_cases(request.get("cases"))

    def render(self, request: dict[str, Any]):
        profile = request["profile"]
        output = ["import { test, expect } from '@playwright/test';", "import assert from 'node:assert/strict';", "", f"const baseUrl = {json.dumps(profile['base_url'])};", ""]
        helper_import = str(profile.get("helper_import") or "").strip()
        helper_namespace = str(profile.get("helper_namespace") or "h").strip() or "h"
        if helper_import:
            output.append(f"import * as {helper_namespace} from {json.dumps(helper_import)};")
            output.append("")
        if profile.get("page_object_import"):
            output.append(f"import {{ {profile.get('page_object_class', 'PageObject')} }} from {json.dumps(profile['page_object_import'])};")
            output.append("")
        statuses = []
        for index, case in enumerate(request["cases"], 1):
            name = str(case.get("title") or case["id"])
            setup = lines(case.get("setup")) if case.get("setup") is not None else []
            if helper_import:
                dynamic_helper = re.compile(
                    rf"^const {re.escape(helper_namespace)} = await import\((['\"]){re.escape(helper_import)}\1\);$"
                )
                setup = [line for line in setup if not dynamic_helper.match(line)]
            steps = lines(case.get("steps")) if case.get("steps") is not None else []
            assertions = lines(case.get("assertions")) if case.get("assertions") is not None else []
            missing = [label for label, value in (("setup/login", setup), ("page-object steps", steps), ("assertions", assertions)) if not has_code(value)]
            if missing:
                output += [f"test.skip({json.dumps(name + ' [待补充: ' + ', '.join(missing) + ']')}, async ({{ page }}) => {{", "  // TODO: 引用已确认的页面对象、登录和测试数据约定。", "});", ""]
                status = "scaffolded-disabled"
            else:
                output += [
                    f"test({json.dumps(name)}, async ({{ page }}) => {{",
                    "  await page.goto(baseUrl, { waitUntil: 'domcontentloaded' });",
                ]
                output += [f"  {line}" for line in setup]
                output += [f"  {line}" for line in steps]
                output += [f"  {line}" for line in assertions]
                output += ["});", ""]
                status = "generated"
            statuses.append({"id": str(case["id"]), "requirement_ids": case["requirement_ids"], "title": name, "status": status, "index": index, **trace_fields(case)})
        return "\n".join(output), statuses


def _validate_cases(cases: Any) -> None:
    if not isinstance(cases, list) or not cases:
        raise ValueError("e2e cases 必须为非空数组")
    seen: set[str] = set()
    for index, case in enumerate(cases):
        if not isinstance(case, dict) or not case.get("id") or case["id"] in seen or not isinstance(case.get("requirement_ids"), list) or not case["requirement_ids"]:
            raise ValueError(f"cases[{index}] 必须提供唯一 id 和非空 requirement_ids")
        seen.add(case["id"])


GENERATOR = E2EGenerator()
