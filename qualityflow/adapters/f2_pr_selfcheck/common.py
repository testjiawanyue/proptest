# -*- coding: utf-8 -*-
"""阶段3质量运行器通用工具。

本模块只负责配置读取、命令执行、哈希和证据写入，不包含订单业务逻辑。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import yaml


def now_iso() -> str:
    """返回 Asia/Shanghai 时区的 ISO 时间。"""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")
    except Exception:
        return datetime.now().astimezone().isoformat(timespec="seconds")


def read_json(path: Path) -> Any:
    """读取 UTF-8 JSON。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"无法读取 JSON：{path}：{exc}") from exc


def write_json(path: Path, value: Any) -> None:
    """写入 UTF-8、无 BOM、两空格缩进 JSON。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def read_yaml(path: Path) -> dict[str, Any]:
    """读取顶层为对象的 YAML。"""
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"无法读取 YAML：{path}：{exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"YAML 顶层必须是对象：{path}")
    return value


def write_text(path: Path, value: str) -> None:
    """写入 UTF-8、无 BOM 文本。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8", newline="\n")


def sha256_file(path: Path) -> str:
    """计算文件 SHA-256。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(value: bytes) -> str:
    """计算字节内容 SHA-256。"""
    return hashlib.sha256(value).hexdigest()


def evidence(path: Path, *, evidence_type: str, description: str, root: Path | None = None) -> dict[str, Any]:
    """生成标准证据对象；路径优先使用相对运行目录的形式。"""
    target = path.resolve()
    display: Path | str = target
    if root is not None:
        try:
            display = target.relative_to(root.resolve())
        except ValueError:
            display = target
    return {
        "type": evidence_type,
        "path": str(display).replace("\\", "/"),
        "sha256": sha256_file(target) if target.is_file() else None,
        "redacted": False,
        "description": description,
    }


def find_executable(value: str, search_path: str | None = None) -> str | None:
    """查找可执行文件；路径型配置要求文件真实存在。"""
    candidate = Path(value)
    if candidate.is_absolute() or candidate.parent != Path("."):
        return str(candidate) if candidate.exists() else None
    return shutil.which(value, path=search_path)


def command_env(profile: dict[str, Any], base_env: dict[str, str] | None = None) -> dict[str, str]:
    """根据配置构造子进程环境，默认固定 JDK 17。"""
    env = dict(os.environ)
    # 清理宿主 Python 的路径变量，避免污染独立工具虚拟环境。
    for name in ("PYTHONHOME", "PYTHONPATH", "__PYVENV_LAUNCHER__"):
        env.pop(name, None)
    toolchain = profile.get("toolchain", {}) or {}
    java_home = str(toolchain.get("java_home") or "").strip()
    if java_home:
        env["JAVA_HOME"] = java_home
        java_bin = str(Path(java_home) / "bin")
        env["PATH"] = java_bin + os.pathsep + env.get("PATH", "")
    env["NO_COLOR"] = "1"
    env["CI"] = "1"
    return env


def render_value(value: Any, context: dict[str, str]) -> Any:
    """递归替换配置中的花括号占位符。"""
    if isinstance(value, str):
        rendered = value
        for key, replacement in context.items():
            rendered = rendered.replace("{" + key + "}", replacement)
        return rendered
    if isinstance(value, list):
        return [render_value(item, context) for item in value]
    if isinstance(value, dict):
        return {key: render_value(item, context) for key, item in value.items()}
    return value


def safe_filename(value: str, fallback: str = "command") -> str:
    """把检查 ID 转为可安全落盘的名称。"""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-")
    return cleaned or fallback


@dataclass
class CommandResult:
    """一次外部命令执行结果。"""

    check_id: str
    command: list[str]
    cwd: str
    started_at: str
    finished_at: str
    duration_sec: float
    exit_code: int | None
    timed_out: bool
    stdout: str
    stderr: str
    error: str
    log_path: str | None = None

    @property
    def passed(self) -> bool:
        """命令成功完成且退出码为0。"""
        return not self.timed_out and not self.error and self.exit_code == 0

    def to_dict(self) -> dict[str, Any]:
        """转为机器可读结果。"""
        return {
            "checkId": self.check_id,
            "command": self.command,
            "commandLine": subprocess.list2cmdline(self.command),
            "cwd": self.cwd,
            "startedAt": self.started_at,
            "finishedAt": self.finished_at,
            "durationSec": self.duration_sec,
            "exitCode": self.exit_code,
            "timedOut": self.timed_out,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "error": self.error,
            "logPath": self.log_path,
            "passed": self.passed,
        }


def run_command(
    *,
    check_id: str,
    executable: str,
    args: Iterable[str],
    cwd: Path,
    env: dict[str, str],
    timeout_sec: int,
    raw_dir: Path,
    log_name: str | None = None,
) -> CommandResult:
    """执行外部命令并保存原始日志。

    Windows 下 .cmd/.bat 通过 cmd.exe 启动；其他可执行文件直接启动，
    避免经过 PowerShell 解释器造成二次转义问题。
    """
    started_at = now_iso()
    started = time.perf_counter()
    args_list = [str(item) for item in args]
    command = [executable, *args_list]
    stdout = ""
    stderr = ""
    error = ""
    exit_code: int | None = None
    timed_out = False

    resolved = find_executable(executable)
    if not resolved:
        error = f"可执行文件不存在：{executable}"
    else:
        command = [resolved, *args_list]
        try:
            if os.name == "nt" and resolved.lower().endswith((".cmd", ".bat")):
                command_line = subprocess.list2cmdline(command)
                invocation = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", command_line]
            else:
                invocation = command
            proc = subprocess.run(
                invocation,
                cwd=str(cwd),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
                check=False,
            )
            stdout = proc.stdout or ""
            stderr = proc.stderr or ""
            exit_code = proc.returncode
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
            error = f"命令超过 {timeout_sec} 秒"
        except FileNotFoundError:
            error = f"可执行文件不存在：{resolved}"
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"

    finished_at = now_iso()
    duration_sec = round(time.perf_counter() - started, 3)
    log_path: Path | None = None
    if log_name:
        log_path = raw_dir / log_name
        lines = [
            f"检查ID: {check_id}",
            f"命令: {subprocess.list2cmdline(command)}",
            f"工作目录: {cwd}",
            f"开始时间: {started_at}",
            f"结束时间: {finished_at}",
            f"退出码: {exit_code}",
            f"超时: {timed_out}",
            f"错误: {error}",
            "",
            "===== STDOUT =====",
            stdout,
            "===== STDERR =====",
            stderr,
        ]
        write_text(log_path, "\n".join(lines) + "\n")

    return CommandResult(
        check_id=check_id,
        command=command,
        cwd=str(cwd),
        started_at=started_at,
        finished_at=finished_at,
        duration_sec=duration_sec,
        exit_code=exit_code,
        timed_out=timed_out,
        stdout=stdout,
        stderr=stderr,
        error=error,
        log_path=str(log_path) if log_path else None,
    )


def any_match(path: str, patterns: Iterable[str]) -> bool:
    """按 glob 规则检查路径是否匹配。"""
    from fnmatch import fnmatch

    normalized = path.replace("\\", "/")
    for pattern in patterns:
        candidate = str(pattern).replace("\\", "/")
        if fnmatch(normalized, candidate):
            return True
        if candidate.endswith("/**") and normalized.startswith(candidate[:-3].rstrip("/") + "/"):
            return True
        if normalized == candidate:
            return True
    return False


def repo_relative(repo_root: Path, path: Path) -> str:
    """返回仓库相对路径，无法相对化时返回绝对路径。"""
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()