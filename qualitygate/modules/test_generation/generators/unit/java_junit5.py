"""Java JUnit 5 单元测试渲染器。"""
from __future__ import annotations

from typing import Any

from generators.common import has_code, identifier, lines as text_lines, trace_fields


def render(request: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    profile = request["profile"]
    package = str(profile.get("package") or "").strip()
    class_name = identifier(str(profile["target_class"]), "Target")
    imports = list(profile.get("imports", []) or [])
    test_imports = ["org.junit.jupiter.api.Test"]
    if any("assert" in " ".join(text_lines(case.get("assert"))).lower() for case in request["cases"]):
        test_imports.append("static org.junit.jupiter.api.Assertions.*")
    all_imports = list(dict.fromkeys(test_imports + [str(item) for item in imports]))
    result: list[str] = []
    if package:
        result += [f"package {package};", ""]
    result += [f"import {item};" for item in all_imports]
    result += ["", "/**", f" * {profile.get('description') or class_name + ' 单元测试'}", " * 由通用测试生成器生成；逐项映射到需求并保留输入来源摘要。", " */", f"class {identifier(str(profile.get('test_class') or class_name + 'GeneratedTest'), 'GeneratedTest')}", "{"]
    statuses: list[dict[str, Any]] = []
    for case in request["cases"]:
        method = identifier(str(case.get("method_name") or f"test_{case['id']}"), "test_case")
        title = str(case.get("title") or case["id"]).replace("\n", " ")
        arrange = text_lines(case.get("arrange"))
        act = str(case.get("act") or "").splitlines()
        assertions = text_lines(case.get("assert"))
        complete = has_code(arrange) and has_code(act) and has_code(assertions)
        result += ["    @Test", f"    void {method}()", "    {", f"        // 用例：{title}", f"        // 需求：{', '.join(str(item) for item in case['requirement_ids'])}"]
        if not complete:
            result.append("        org.junit.jupiter.api.Assumptions.assumeTrue(false, \"待补齐 Arrange/Act/Assert 后启用\");")
        else:
            result.extend("        " + value if value else "" for value in arrange)
            result.append("")
            result.extend("        " + value if value else "" for value in act)
            result.append("")
            result.extend("        " + value if value else "" for value in assertions)
        result += ["    }", ""]
        status = "generated" if complete else "scaffolded-disabled"
        statuses.append({"id": case["id"], "requirement_ids": case["requirement_ids"], "title": title, "method_name": method, "status": status, **trace_fields(case)})
    result += ["}", ""]
    return "\n".join(result), statuses
