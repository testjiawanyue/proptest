"""各类型生成器共享的安全文本处理。"""
from __future__ import annotations

import re
from typing import Any


def identifier(value: str, fallback: str) -> str:
    result = re.sub(r"[^A-Za-z0-9_$]", "_", value.strip())
    if not result:
        result = fallback
    if result[0].isdigit():
        result = "test_" + result
    return result


def lines(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return value.splitlines()
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    raise ValueError("arrange/assert 必须是字符串或字符串数组")


def has_code(value: Any) -> bool:
    """注释和 TODO 不能算作可执行测试步骤或断言。"""
    for line in lines(value):
        candidate = line.strip()
        if not candidate or candidate.startswith(("//", "#", "/*", "*", "*/")):
            continue
        if "TODO" in candidate.upper() or "待补充" in candidate:
            continue
        return True
    return False


def string_list(value: Any) -> list[str]:
    """规范化追踪 ID 数组。"""
    if value is None:
        return []
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def trace_fields(case: dict[str, Any]) -> dict[str, list[str]]:
    """返回覆盖报告使用的测试点和断言追踪字段。"""
    return {
        "test_point_ids": string_list(case.get("test_point_ids")),
        "assertion_ids": string_list(case.get("assertion_ids")),
    }
