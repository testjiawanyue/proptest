"""生成 Spring Boot + JUnit 5 集成测试骨架。"""
from __future__ import annotations

import json
from typing import Any

from generators.common import has_code, identifier, lines, trace_fields


class IntegrationGenerator:
    generation_type = "integration"

    def validate(self, request: dict[str, Any]) -> None:
        profile = request.get("profile")
        if not isinstance(profile, dict) or profile.get("framework") != "java-spring-junit5":
            raise ValueError("integration profile.framework 必须为 java-spring-junit5")
        missing = [key for key in ("output_file", "test_class", "package") if not str(profile.get(key) or "").strip()]
        if missing:
            raise ValueError(f"integration profile 缺少字段：{', '.join(missing)}")
        _validate_cases(request.get("cases"))

    def render(self, request: dict[str, Any]):
        profile = request["profile"]
        output = []
        package = str(profile["package"])
        if package:
            output += [f"package {package};", ""]
        spring_boot_test = profile.get("spring_boot_test", True)
        imports = list(dict.fromkeys([
            "org.junit.jupiter.api.Test",
            "org.junit.jupiter.api.Disabled",
            *( ["org.springframework.boot.test.context.SpringBootTest"] if spring_boot_test else [] ),
            *( ["org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc"] if spring_boot_test and profile.get("auto_configure_mock_mvc") else [] ),
            *profile.get("imports", []),
        ]))
        output += [f"import {item};" for item in imports]
        annotations = ["@SpringBootTest"] if spring_boot_test else []
        if spring_boot_test and profile.get("auto_configure_mock_mvc"):
            annotations.append("@AutoConfigureMockMvc")
        annotations.extend(str(item) for item in profile.get("class_annotations", []))
        output += ["", *annotations, f"class {identifier(str(profile['test_class']), 'GeneratedIntegrationTest')} {{", ""]
        output += [f"    {line}" for line in lines(profile.get("field_declarations"))]
        if profile.get("field_declarations"):
            output.append("")
        statuses = []
        for index, case in enumerate(request["cases"], 1):
            name = identifier(str(case.get("method_name") or f"test_{case['id']}"), f"test_{index}")
            title = str(case.get("title") or case["id"])
            snippets = {key: lines(case.get(key)) for key in ("arrange", "act", "assert")}
            missing = [key for key, value in snippets.items() if not has_code(value)]
            if missing:
                output += ["    @Test", f"    @Disabled({json.dumps('待补充: ' + ', '.join(missing) + ' — ' + title, ensure_ascii=False)})", f"    void {name}() {{", "        // TODO: 按项目容器、fixture、事务和清理约定补齐集成步骤。", "    }", ""]
                status = "scaffolded-disabled"
            else:
                output += ["    @Test", f"    void {name}() {{"]
                for key in ("arrange", "act", "assert"):
                    output += [f"        {line}" for line in snippets[key]]
                output += ["    }", ""]
                status = "generated"
            statuses.append(_status(case, status, index))
        output += ["}", ""]
        return "\n".join(output), statuses


def _validate_cases(cases: Any) -> None:
    if not isinstance(cases, list) or not cases:
        raise ValueError("integration cases 必须为非空数组")
    seen: set[str] = set()
    for index, case in enumerate(cases):
        if not isinstance(case, dict) or not case.get("id") or case["id"] in seen or not isinstance(case.get("requirement_ids"), list) or not case["requirement_ids"]:
            raise ValueError(f"cases[{index}] 必须提供唯一 id 和非空 requirement_ids")
        seen.add(case["id"])


def _status(case: dict[str, Any], status: str, index: int) -> dict[str, Any]:
    return {"id": str(case["id"]), "requirement_ids": case["requirement_ids"], "title": str(case.get("title") or case["id"]), "status": status, "index": index, **trace_fields(case)}


GENERATOR = IntegrationGenerator()
