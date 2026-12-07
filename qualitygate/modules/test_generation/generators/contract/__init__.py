"""基于明确接口契约生成 Node Fetch 契约测试。"""
from __future__ import annotations

import json
from typing import Any

from generators.common import has_code, lines, trace_fields


class ContractGenerator:
    generation_type = "contract"

    def validate(self, request: dict[str, Any]) -> None:
        profile = request.get("profile")
        if not isinstance(profile, dict) or profile.get("framework") != "node-test-fetch":
            raise ValueError("contract profile.framework 必须为 node-test-fetch")
        if not profile.get("output_file") or not profile.get("base_url"):
            raise ValueError("contract profile 必须提供 output_file 和 base_url")
        cases = request.get("cases")
        if not isinstance(cases, list) or not cases:
            raise ValueError("contract cases 必须为非空数组")
        _validate_case_ids(cases)

    def render(self, request: dict[str, Any]):
        profile = request["profile"]
        cases = request["cases"]
        output = ["import test from 'node:test';", "import assert from 'node:assert/strict';", "", f"const baseUrl = {json.dumps(profile['base_url'])};", ""]
        statuses = []
        for index, case in enumerate(cases, 1):
            missing = [key for key in ("method", "path", "expected_status") if case.get(key) is None]
            assertions = lines(case.get("assertions")) if case.get("assertions") is not None else []
            if not has_code(assertions):
                missing.append("assertions")
            name = str(case.get("title") or case["id"])
            if missing:
                output += [f"test.skip({json.dumps(name + ' [待补充: ' + ', '.join(missing) + ']')}, async () => {{", "  // TODO: 根据正式契约补充方法、路径、状态码和响应字段断言。", "});", ""]
                status = "scaffolded-disabled"
            else:
                method = str(case["method"]).upper()
                body = case.get("request_body")
                setup = lines(case.get("request_setup")) if case.get("request_setup") is not None else []
                request_headers = lines(case.get("request_headers")) if case.get("request_headers") is not None else []
                output += [f"test({json.dumps(name)}, async (t) => {{"]
                output += [f"  {line}" for line in setup]
                output += [f"  const response = await fetch(new URL({json.dumps(case['path'])}, baseUrl), {{", f"    method: {json.dumps(method)},", "    headers: { 'content-type': 'application/json',"]
                output += [f"      {line}" for line in request_headers]
                output.append("    },")
                if body is not None:
                    output.append(f"    body: JSON.stringify({json.dumps(body, ensure_ascii=False)}),")
                elif case.get("request_body_code"):
                    output.append(f"    body: JSON.stringify({case['request_body_code']}),")
                output += ["  });", f"  assert.equal(response.status, {int(case['expected_status'])});"]
                assertion_text = "\n".join(assertions)
                if case.get("response_json") or "actual" in assertion_text:
                    output.append("  const actual = await response.json();")
                output += [f"  {line}" for line in assertions]
                output += ["});", ""]
                status = "generated"
            statuses.append(_case_status(case, status, index))
        return "\n".join(output), statuses


def _validate_case_ids(cases: list[Any]) -> None:
    seen: set[str] = set()
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise ValueError(f"cases[{index}] 必须是对象")
        case_id = str(case.get("id") or "").strip()
        reqs = case.get("requirement_ids")
        if not case_id or case_id in seen or not isinstance(reqs, list) or not reqs:
            raise ValueError(f"cases[{index}] 必须提供唯一 id 和非空 requirement_ids")
        seen.add(case_id)


def _case_status(case: dict[str, Any], status: str, index: int) -> dict[str, Any]:
    return {"id": str(case["id"]), "requirement_ids": case["requirement_ids"], "title": str(case.get("title") or case["id"]), "status": status, "index": index, **trace_fields(case)}


GENERATOR = ContractGenerator()
