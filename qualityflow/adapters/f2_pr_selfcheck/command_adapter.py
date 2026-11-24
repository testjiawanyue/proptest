# -*- coding: utf-8 -*-
"""配置驱动的构建和静态检查命令适配器。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .common import CommandResult, render_value, run_command


def run_profile_command(
    *,
    check_id: str,
    profile: dict[str, Any],
    command_key: str,
    context: dict[str, str],
    raw_dir: Path,
    env: dict[str, str],
) -> CommandResult:
    """执行配置档中的一条命名命令。"""
    commands = profile.get("commands", {}) or {}
    spec = commands.get(command_key)
    if not isinstance(spec, dict):
        raise ValueError(f"阶段3配置缺少命令：{command_key}")

    rendered = render_value(spec, context)
    executable = str(rendered.get("executable") or "").strip()
    args = rendered.get("args") or []
    cwd_value = str(rendered.get("cwd") or context["repo_root"])
    timeout_sec = int(rendered.get("timeout_sec") or 600)
    log_name = str(rendered.get("log") or f"{command_key}.log")
    if not executable:
        raise ValueError(f"命令 {command_key} 未配置 executable")
    if not isinstance(args, list):
        raise ValueError(f"命令 {command_key} 的 args 必须是数组")

    return run_command(
        check_id=check_id,
        executable=executable,
        args=[str(item) for item in args],
        cwd=Path(cwd_value),
        env=env,
        timeout_sec=timeout_sec,
        raw_dir=raw_dir,
        log_name=log_name,
    )