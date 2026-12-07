# -*- coding: utf-8 -*-
"""阶段3模块边界和依赖方向检查。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .common import any_match, now_iso, sha256_file, write_json


def run_architecture_check(
    *,
    profile: dict[str, Any],
    repo_root: Path,
    changed_files: list[str],
    raw_dir: Path,
    run_dir: Path,
) -> dict[str, Any]:
    """检查变更范围、必要入口和禁止的逆向依赖。"""
    config = profile.get("architecture", {}) or {}
    scope = profile.get("scope", {}) or {}
    findings: list[dict[str, Any]] = []

    allowed = list(scope.get("allowed_paths", []) or [])
    forbidden = list(scope.get("forbidden_paths", []) or [])
    # 模块名不能写死在适配器里：同一份检查逻辑要给订单、产品列表、返送納品書等多个模块用。
    module_label = str(profile.get("module_label") or profile.get("module") or "当前模块")
    for rel in changed_files:
        if any_match(rel, forbidden):
            findings.append(
                {
                    "id": f"ARCH-{len(findings) + 1:04d}",
                    "source": "architecture",
                    "severity": "ERROR",
                    "file": rel,
                    "message": "变更命中禁止路径",
                    "status": "failed",
                }
            )
        elif allowed and not any_match(rel, allowed):
            findings.append(
                {
                    "id": f"ARCH-{len(findings) + 1:04d}",
                    "source": "architecture",
                    "severity": "ERROR",
                    "file": rel,
                    "message": f"变更不在{module_label}模块允许路径内",
                    "status": "failed",
                }
            )

    for rel in config.get("required_controller_paths", []) or []:
        if not (repo_root / rel).is_file():
            findings.append(
                {
                    "id": f"ARCH-{len(findings) + 1:04d}",
                    "source": "architecture",
                    "severity": "ERROR",
                    "file": rel,
                    "message": "模块配置声明的必需Controller不存在",
                    "status": "failed",
                }
            )

    forbidden_terms = [str(item).lower() for item in config.get("forbidden_import_terms", []) or []]
    for rel in changed_files:
        path = repo_root / rel
        if not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
            continue
        if path.suffix.lower() not in {".java", ".xml", ".vue", ".js", ".mjs", ".ts", ".json", ".yaml", ".yml"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace").lower()
        except Exception:
            continue
        for term in forbidden_terms:
            if term and term in text:
                findings.append(
                    {
                        "id": f"ARCH-{len(findings) + 1:04d}",
                        "source": "architecture",
                        "severity": "ERROR",
                        "file": rel,
                        "message": f"业务代码出现禁止的质量引擎依赖标识：{term}",
                        "status": "failed",
                    }
                )

    status = "failed" if findings else "passed"
    output = raw_dir / "architecture-check.json"
    payload = {
        "schemaVersion": "1.0",
        "completedAt": now_iso(),
        "status": status,
        "changedFiles": changed_files,
        "findings": findings,
        "summary": {"total": len(findings)},
    }
    write_json(output, payload)
    return {
        "status": status,
        "message": "架构边界检查通过" if status == "passed" else f"架构边界检查发现 {len(findings)} 项问题",
        "findings": findings,
        "evidence": [
            {
                "type": "architecture-check",
                "path": str(output.relative_to(run_dir)).replace("\\", "/"),
                "sha256": sha256_file(output),
                "redacted": False,
                "description": "模块范围、入口和依赖方向检查结果",
            }
        ],
    }