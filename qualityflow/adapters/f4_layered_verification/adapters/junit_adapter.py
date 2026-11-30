# -*- coding: utf-8 -*-
"""JUnit XML 结果归一化。"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def parse_junit(path: Path | str) -> dict[str, Any]:
    """把 JUnit XML 转换为 F4 案例结果；解析失败时返回 error。"""
    target = Path(path)
    try:
        root = ET.parse(target).getroot()
    except Exception as exc:
        return {
            "status": "error",
            "message": f"JUnit XML 解析失败：{exc}",
            "cases": [],
            "counts": {"total": 0, "passed": 0, "failed": 0, "error": 1, "skipped": 0},
            "artifacts": [str(target)],
        }
    cases: list[dict[str, Any]] = []
    nodes = [root] if root.tag == "testcase" else list(root.iter("testcase"))
    for node in nodes:
        name = node.get("name") or "unnamed"
        classname = node.get("classname") or ""
        status = "passed"
        message = ""
        if node.find("failure") is not None:
            status = "failed"
            message = node.findtext("failure") or "JUnit failure"
        elif node.find("error") is not None:
            status = "error"
            message = node.findtext("error") or "JUnit error"
        elif node.find("skipped") is not None:
            status = "skipped"
            message = node.findtext("skipped") or "JUnit skipped"
        cases.append(
            {
                "case_id": f"{classname}.{name}".strip("."),
                "name": name,
                "classname": classname,
                "status": status,
                "message": message,
                "duration_sec": node.get("time"),
            }
        )
    counts = {key: sum(1 for item in cases if item["status"] == key) for key in ("passed", "failed", "error", "skipped")}
    counts["total"] = len(cases)
    if counts["failed"] or counts["error"]:
        status = "failed" if counts["failed"] else "error"
    elif counts["skipped"]:
        status = "unconfirmed"
    else:
        status = "passed"
    return {
        "status": status,
        "message": f"JUnit 共 {counts['total']} 项，通过 {counts['passed']}，失败 {counts['failed']}，错误 {counts['error']}",
        "cases": cases,
        "counts": counts,
        "artifacts": [str(target)],
    }
