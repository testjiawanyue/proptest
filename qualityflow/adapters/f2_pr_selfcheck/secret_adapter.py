# -*- coding: utf-8 -*-
"""Secret、Token、密码和私钥特征扫描适配器。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from .common import now_iso, sha256_file, write_json


TEXT_SUFFIXES = {
    ".java", ".xml", ".vue", ".js", ".mjs", ".ts", ".json", ".yaml", ".yml",
    ".properties", ".sql", ".md", ".txt", ".html", ".css", ".sh", ".ps1",
}


def _iter_files(repo_root: Path, paths: Iterable[str], exclude_dirs: set[str]) -> list[Path]:
    """展开文件或目录并按排除目录过滤。"""
    result: set[Path] = set()
    for rel in paths:
        target = repo_root / rel
        if not target.exists():
            continue
        candidates = [target] if target.is_file() else list(target.rglob("*"))
        for candidate in candidates:
            if not candidate.is_file():
                continue
            if any(part in exclude_dirs for part in candidate.parts):
                continue
            if candidate.suffix.lower() not in TEXT_SUFFIXES:
                continue
            result.add(candidate.resolve())
    return sorted(result)


def scan_secrets(
    *,
    profile: dict[str, Any],
    repo_root: Path,
    raw_dir: Path,
    run_dir: Path,
    changed_files: list[str],
) -> dict[str, Any]:
    """执行Secret扫描并生成脱敏证据。"""
    config = profile.get("secret_scan", {}) or {}
    exclude_dirs = {str(item) for item in config.get("exclude_dirs", [])}
    paths = list(changed_files) if config.get("scan_changed_files", True) and changed_files else list(config.get("scan_paths", []))
    files = _iter_files(repo_root, paths, exclude_dirs)
    max_bytes = int(config.get("max_file_bytes") or 2 * 1024 * 1024)
    rules: list[tuple[str, re.Pattern[str]]] = []
    for item in config.get("patterns", []) or []:
        try:
            rules.append((str(item.get("id") or "secret-rule"), re.compile(str(item.get("regex") or ""))))
        except re.error:
            continue

    findings: list[dict[str, Any]] = []
    scanned = 0
    for path in files:
        try:
            if path.stat().st_size > max_bytes:
                continue
            raw = path.read_bytes()
            if b"\x00" in raw:
                continue
            text = raw.decode("utf-8", errors="replace")
        except Exception:
            continue
        scanned += 1
        rel = path.relative_to(repo_root).as_posix()
        for line_number, line in enumerate(text.splitlines(), start=1):
            if "${" in line or "{{" in line:
                continue
            for rule_id, pattern in rules:
                match = pattern.search(line)
                if not match:
                    continue
                findings.append(
                    {
                        "id": f"SECRET-{len(findings) + 1:04d}",
                        "source": "secret-scan",
                        "ruleId": rule_id,
                        "severity": "ERROR",
                        "file": rel,
                        "line": line_number,
                        "column": int(match.start()) + 1,
                        "message": "疑似敏感凭据；具体值已脱敏，不在证据中保存",
                        "status": "failed",
                        "disposition": "pending",
                    }
                )

    status = "failed" if findings else "passed"
    payload = {
        "schemaVersion": "1.0",
        "completedAt": now_iso(),
        "status": status,
        "scannedFiles": scanned,
        "findings": findings,
        "summary": {"total": len(findings), "scannedFiles": scanned},
        "note": "扫描结果不保存命中的敏感原文。",
    }
    output = raw_dir / "secret-scan.json"
    write_json(output, payload)
    return {
        "status": status,
        "message": f"Secret扫描完成：{scanned} 个文件，命中 {len(findings)} 项",
        "findings": findings,
        "evidence": [
            {
                "type": "secret-scan",
                "path": str(output.relative_to(run_dir)).replace("\\", "/"),
                "sha256": sha256_file(output),
                "redacted": True,
                "description": "脱敏Secret扫描结果",
            }
        ],
    }