# -*- coding: utf-8 -*-
"""Node test/TAP 文本结果归一化。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def parse_node_test(path: Path | str) -> dict[str, Any]:
    """解析 node --test 常见的 TAP 输出。"""
    target = Path(path)
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return {
            "status": "error",
            "message": f"Node test 输出无法读取：{exc}",
            "cases": [],
            "counts": {"total": 0, "passed": 0, "failed": 0, "error": 1, "skipped": 0},
            "artifacts": [str(target)],
        }
    cases: list[dict[str, Any]] = []
    pattern = re.compile(r"^\s*(not ok|ok)\s+(\d+)\s*-?\s*(.*?)(?:\s+#\s*(SKIP|TODO).*)?$", re.IGNORECASE)
    for line in text.splitlines():
        match = pattern.match(line)
        if not match:
            continue
        marker, number, name, directive = match.groups()
        status = "passed" if marker.lower() == "ok" else "failed"
        if directive:
            status = "skipped"
        cases.append({"case_id": f"node-{number}", "name": name.strip(), "status": status, "message": ""})
    failed = sum(1 for item in cases if item["status"] == "failed")
    skipped = sum(1 for item in cases if item["status"] == "skipped")
    passed = sum(1 for item in cases if item["status"] == "passed")
    if failed:
        status = "failed"
    elif not cases:
        status = "unconfirmed"
    elif skipped:
        status = "unconfirmed"
    else:
        status = "passed"
    return {
        "status": status,
        "message": f"Node test 共 {len(cases)} 项，通过 {passed}，失败 {failed}，跳过 {skipped}",
        "cases": cases,
        "counts": {"total": len(cases), "passed": passed, "failed": failed, "error": 0, "skipped": skipped},
        "artifacts": [str(target)],
    }
