# -*- coding: utf-8 -*-
"""F3 静态安全扫描：REV-009 的工具分发。

CodeQL 对私有仓库需要 GitHub Advanced Security 许可，本地 CLI 不能绕过许可条款，
所以在许可闭环之前 REV-009 由 Semgrep 提供确定性证据：

- ``static_security.tool: semgrep``（默认）——已装、已验、能出 JSON 和 SARIF；
- ``static_security.tool: codeql``——取得许可并确认 ``license_confirmed`` 后切回。

两种工具产出同一套证据形状，REV-009 的判定和 ``validate-run`` 不需要分支。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from adapters.f2_pr_selfcheck.common import now_iso
from adapters.f2_pr_selfcheck.semgrep_adapter import run_semgrep

from .codeql_adapter import run_codeql_check

SUPPORTED_TOOLS = {"semgrep", "codeql"}


def run_static_security_check(
    *,
    profile: dict[str, Any],
    manifest: dict[str, Any],
    repo_root: Path,
    raw_dir: Path,
    run_dir: Path,
    env: dict[str, str],
    preview: bool = False,
) -> dict[str, Any]:
    """按配置执行静态安全扫描并返回 REV-009 所需结果。"""
    config = profile.get("static_security") or {}
    tool = str(config.get("tool") or "semgrep").strip().lower()
    if tool not in SUPPORTED_TOOLS:
        return {
            "status": "error",
            "message": f"未知静态安全工具：{tool}；仅支持 {', '.join(sorted(SUPPORTED_TOOLS))}",
            "findings": [],
            "evidence": [],
            "metadata": {"tool": tool, "supported": sorted(SUPPORTED_TOOLS)},
        }

    if tool == "codeql":
        result = run_codeql_check(
            profile=profile,
            manifest=manifest,
            repo_root=repo_root,
            raw_dir=raw_dir,
            run_dir=run_dir,
            env=env,
            preview=preview,
        )
        result["metadata"] = {
            "tool": "codeql",
            "preview": bool(preview),
            "license_confirmed": bool((profile.get("codeql") or {}).get("license_confirmed")),
            "completed_at": now_iso(),
        }
        return result

    semgrep_config = {key: value for key, value in config.items() if key not in {"tool", "note"}}
    semgrep_config.setdefault("scan_mode", "configured-targets")
    result = run_semgrep(
        profile={"semgrep": semgrep_config},
        repo_root=repo_root,
        raw_dir=raw_dir,
        run_dir=run_dir,
        changed_files=[],
        env=env,
        scan_full=True,
    )
    result["metadata"] = {
        "tool": "semgrep",
        "scan_mode": str(semgrep_config.get("scan_mode")),
        "configs": list(semgrep_config.get("configs") or []),
        "targets": list(semgrep_config.get("targets") or []),
        "blocking_severities": list(semgrep_config.get("blocking_severities") or []),
        "codeql_retained_as_enhancement": True,
        "completed_at": now_iso(),
    }
    return result
