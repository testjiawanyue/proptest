# -*- coding: utf-8 -*-
"""Git差异、工作树指纹和PR范围证据适配器。"""
from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path
from typing import Any

from .common import now_iso, sha256_bytes, sha256_file, write_json, write_text

# git 对非 ASCII / 特殊字符路径默认输出 C 风格八进制转义（如 \346\250\241），
# 直接和白名单比对必然不匹配。统一关闭 quotepath，并保留一层解码兜底。
_OCTAL_ESCAPE = re.compile(rb"\\([0-7]{3})")


def _git(repo: Path, args: list[str], *, binary: bool = False) -> tuple[int, bytes, bytes]:
    """执行Git命令并返回原始字节。"""
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=str(repo),
        capture_output=True,
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _git_text(repo: Path, args: list[str]) -> str:
    """执行Git文本命令；失败时返回空字符串并保留调用方可解释语义。"""
    code, stdout, stderr = _git(repo, args)
    if code != 0:
        return ""
    return stdout.decode("utf-8", errors="replace").strip()


def _unquote_path(line: str) -> str:
    """还原 git 带引号的路径（含八进制转义），避免白名单匹配不到。"""
    text = line.strip()
    if len(text) < 2 or not (text.startswith('"') and text.endswith('"')):
        return text
    raw = text[1:-1].encode("utf-8", errors="surrogateescape")

    def _replace(match: "re.Match[bytes]") -> bytes:
        return bytes([int(match.group(1), 8)])

    raw = _OCTAL_ESCAPE.sub(_replace, raw)
    raw = raw.replace(b'\\"', b'"').replace(b"\\\\", b"\\")
    return raw.decode("utf-8", errors="replace")


def _split_lines(value: str) -> list[str]:
    """把Git输出拆成非空相对路径。"""
    paths = [_unquote_path(line).replace("\\", "/") for line in value.splitlines()]
    return [item for item in paths if item]


def current_commit(repo: Path) -> str:
    """读取当前HEAD提交号。"""
    return _git_text(repo, ["rev-parse", "HEAD"])


def current_branch(repo: Path) -> str:
    """读取当前分支名；分离头指针时返回HEAD。"""
    value = _git_text(repo, ["rev-parse", "--abbrev-ref", "HEAD"])
    return value or "HEAD"


def remote_urls(repo: Path) -> dict[str, str]:
    """读取Git远端地址。"""
    text = _git_text(repo, ["remote", "-v"])
    result: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] not in result:
            result[parts[0]] = parts[1]
    return result


def status_lines(repo: Path) -> list[str]:
    """读取工作树状态。"""
    code, stdout, _ = _git(repo, ["status", "--short"])
    if code != 0:
        return []
    return stdout.decode("utf-8", errors="replace").splitlines()


def changed_files(repo: Path, base_commit: str, head_commit: str | None = None) -> list[str]:
    """读取指定提交范围及当前未跟踪文件。"""
    files: set[str] = set()
    if head_commit:
        output = _git_text(repo, ["diff", "--name-only", base_commit, head_commit])
    else:
        output = _git_text(repo, ["diff", "--name-only", base_commit])
    files.update(_split_lines(output))
    if not head_commit:
        untracked = _git_text(repo, ["ls-files", "--others", "--exclude-standard"])
        files.update(_split_lines(untracked))
    return sorted(files)


def worktree_fingerprint(repo: Path, base_commit: str) -> dict[str, Any]:
    """计算包含已跟踪差异和未跟踪文件内容的稳定指纹。"""
    code, diff_bytes, stderr = _git(repo, ["diff", "--binary", base_commit], binary=True)
    if code != 0:
        return {
            "status": "error",
            "fingerprint": None,
            "error": stderr.decode("utf-8", errors="replace").strip(),
            "baseCommit": base_commit,
        }

    digest = hashlib.sha256()
    digest.update(b"DIFF\0")
    digest.update(diff_bytes)
    digest.update(b"\0UNTRACKED\0")

    untracked = _split_lines(_git_text(repo, ["ls-files", "--others", "--exclude-standard"]))
    untracked_entries: list[dict[str, str]] = []
    for rel in untracked:
        path = repo / rel
        if not path.is_file() or any(part in {".git", "node_modules", "dist", "target"} for part in path.parts):
            continue
        file_hash = sha256_file(path)
        digest.update(rel.encode("utf-8"))
        digest.update(bytes.fromhex(file_hash))
        untracked_entries.append({"path": rel, "sha256": file_hash})

    return {
        "status": "clean" if not diff_bytes and not untracked_entries else "dirty",
        "fingerprint": digest.hexdigest(),
        "baseCommit": base_commit,
        "diffSha256": sha256_bytes(diff_bytes),
        "trackedDiffBytes": len(diff_bytes),
        "untracked": untracked_entries,
        "capturedAt": now_iso(),
    }


def capture_repository(
    *,
    repo: Path,
    base_commit: str,
    head_commit: str | None,
    raw_dir: Path,
    run_dir: Path,
    mode: str,
    pr_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """采集仓库、差异和PR范围证据。"""
    head = head_commit or current_commit(repo)
    files = changed_files(repo, base_commit, head_commit if mode == "pull-request" else None)
    status = status_lines(repo)
    remote = remote_urls(repo)
    fingerprint = worktree_fingerprint(repo, base_commit)

    if mode == "pull-request":
        code, diff_bytes, diff_error = _git(repo, ["diff", "--binary", base_commit, head])
    else:
        code, diff_bytes, diff_error = _git(repo, ["diff", "--binary", base_commit])

    diff_path = raw_dir / "review-diff.patch"
    if code == 0:
        write_text(diff_path, diff_bytes.decode("utf-8", errors="replace"))
        diff_sha = sha256_bytes(diff_bytes)
    else:
        write_text(diff_path, "")
        diff_sha = None

    result = {
        "schemaVersion": "1.0",
        "mode": mode,
        "capturedAt": now_iso(),
        "repo": str(repo.resolve()),
        "branch": current_branch(repo),
        "baseCommit": base_commit,
        "headCommit": head,
        "remoteUrls": remote,
        "statusLines": status,
        "worktreeStatus": "clean" if not status else "dirty",
        "changedFiles": files,
        "changedFileCount": len(files),
        "diffPath": str(diff_path.relative_to(run_dir)).replace("\\", "/"),
        "diffSha256": diff_sha,
        "diffError": diff_error.decode("utf-8", errors="replace").strip() if code != 0 else "",
        "worktreeFingerprint": fingerprint,
        "pr": pr_metadata or None,
    }
    write_json(raw_dir / "git-scope.json", result)
    return result