# -*- coding: utf-8 -*-
"""CodeRabbit CLI调用适配器。

命令和参数全部来自配置，避免把未经确认的CLI参数硬编码进执行器。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .common import read_json, run_command, sha256_file


ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _parse_json_output(text: str) -> tuple[Any | None, str]:
    """从CLI标准输出中提取JSON对象或数组。"""
    cleaned = ANSI_RE.sub("", text or "").strip()
    if not cleaned:
        return None, "CodeRabbit CLI标准输出为空"
    try:
        return json.loads(cleaned), ""
    except Exception:
        start_candidates = [index for index in (cleaned.find("{"), cleaned.find("[")) if index >= 0]
        if not start_candidates:
            return None, "CodeRabbit CLI输出中未找到JSON"
        start = min(start_candidates)
        for end in range(len(cleaned), start, -1):
            snippet = cleaned[start:end].strip()
            if not snippet or snippet[-1] not in "}]":
                continue
            try:
                return json.loads(snippet), ""
            except Exception:
                continue
        return None, "CodeRabbit CLI输出不是可解析JSON"


def run_coderabbit_cli(
    *,
    config: dict[str, Any],
    repo_root: Path,
    raw_dir: Path,
    env: dict[str, str],
) -> tuple[Any | None, str, dict[str, Any] | None, Path | None]:
    """按配置执行CodeRabbit CLI并返回解析结果、命令记录和日志路径。"""
    executable = str(config.get("executable") or "").strip()
    if not executable:
        return None, "CodeRabbit CLI已启用但未配置executable", None, None
    args = [str(item) for item in config.get("args", []) or []]
    timeout_sec = int(config.get("timeout_sec") or 900)
    cwd_value = str(config.get("cwd") or "{repo_root}")
    cwd = repo_root if cwd_value == "{repo_root}" else Path(cwd_value.replace("{repo_root}", str(repo_root))).resolve()
    log_name = str(config.get("log") or "coderabbit-command.log")
    result = run_command(
        check_id="AI-001",
        executable=executable,
        args=args,
        cwd=cwd,
        env=env,
        timeout_sec=timeout_sec,
        raw_dir=raw_dir,
        log_name=log_name,
    )
    log_path = Path(result.log_path) if result.log_path else None
    if not result.passed:
        return None, result.error or f"CodeRabbit CLI退出码 {result.exit_code}", result.to_dict(), log_path
    output_file = config.get("output_file")
    if output_file:
        path = Path(str(output_file)).resolve()
        try:
            payload = read_json(path)
        except Exception as exc:
            return None, f"CodeRabbit输出文件读取失败：{exc}", result.to_dict(), log_path
        return payload, "", result.to_dict(), log_path
    payload, reason = _parse_json_output(result.stdout)
    return payload, reason, result.to_dict(), log_path
