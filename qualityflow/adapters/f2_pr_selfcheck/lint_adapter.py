# -*- coding: utf-8 -*-
"""Lint结果与既有基线比较。"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .common import CommandResult, now_iso, write_json


ISSUE_RE = re.compile(r"^\s*(\d+):(\d+)\s+(error|warning)\s+(.+?)\s{2,}([@A-Za-z0-9_./-]+)\s*$", re.MULTILINE)


def parse_lint_issues(text: str) -> list[str]:
    """从ESLint stylish输出提取稳定问题指纹。"""
    issues: list[str] = []
    current_file = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.endswith((".js", ".mjs", ".ts", ".vue", ".jsx")) and ":" not in stripped:
            current_file = stripped.replace("\\", "/")
            continue
        match = re.match(r"^(\d+):(\d+)\s+(error|warning)\s+(.*?)\s{2,}([@A-Za-z0-9_./-]+)$", stripped)
        if match:
            line_no, column, level, message, rule = match.groups()
            fingerprint = f"{current_file}|{line_no}|{column}|{level}|{rule}|{message}"
            issues.append(hashlib.sha256(fingerprint.encode("utf-8")).hexdigest())
    return issues


def evaluate_lint(
    *,
    result: CommandResult,
    baseline_file: Path | None,
    raw_dir: Path,
    run_dir: Path,
) -> dict[str, Any]:
    """根据命令退出码和可选基线判定Lint状态。"""
    current = parse_lint_issues((result.stdout or "") + "\n" + (result.stderr or ""))
    baseline: set[str] = set()
    baseline_error = ""
    if baseline_file:
        try:
            payload = json.loads(baseline_file.read_text(encoding="utf-8"))
            items = payload.get("issues", []) if isinstance(payload, dict) else payload
            baseline = {str(item) for item in items}
        except Exception as exc:
            baseline_error = f"Lint基线读取失败：{exc}"

    if result.passed:
        status = "passed"
        message = "Lint通过"
        new_issues: list[str] = []
    elif baseline and not baseline_error:
        new_issues = sorted(set(current) - baseline)
        status = "passed" if not new_issues else "failed"
        message = "Lint存在既有基线问题但无新增问题" if status == "passed" else f"Lint新增 {len(new_issues)} 项问题"
    else:
        new_issues = current
        status = "failed"
        message = baseline_error or (result.error or f"Lint失败，退出码 {result.exit_code}")

    output = raw_dir / "lint-summary.json"
    payload = {
        "schemaVersion": "1.0",
        "completedAt": now_iso(),
        "status": status,
        "message": message,
        "currentIssueCount": len(current),
        "baselineIssueCount": len(baseline),
        "newIssueCount": len(new_issues),
        "newIssues": new_issues,
        "command": result.to_dict(),
    }
    write_json(output, payload)
    evidence: list[dict[str, Any]] = [
        {
            "type": "lint-summary",
            "path": str(output.relative_to(run_dir)).replace("\\", "/"),
            "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
            "redacted": False,
            "description": "Lint失败基线比较结果",
        }
    ]
    if result.log_path:
        evidence.append(
            {
                "type": "lint-log",
                "path": str(Path(result.log_path).resolve().relative_to(run_dir)).replace("\\", "/"),
                "sha256": hashlib.sha256(Path(result.log_path).read_bytes()).hexdigest(),
                "redacted": False,
                "description": "Lint原始日志",
            }
        )
    return {"status": status, "message": message, "findings": [], "evidence": evidence, "payload": payload}