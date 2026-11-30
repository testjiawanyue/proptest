# -*- coding: utf-8 -*-
"""阶段4 CodeQL检查适配器。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .codeql_runner import run_codeql


def run_codeql_check(
    *,
    profile: dict[str, Any],
    manifest: dict[str, Any],
    repo_root: Path,
    raw_dir: Path,
    run_dir: Path,
    env: dict[str, str],
    preview: bool = False,
) -> dict[str, Any]:
    """执行CodeQL并把工具状态映射为REV-009。"""
    return run_codeql(
        profile=profile,
        manifest=manifest,
        repo_root=repo_root,
        raw_dir=raw_dir,
        run_dir=run_dir,
        env=env,
        preview=preview,
    )
