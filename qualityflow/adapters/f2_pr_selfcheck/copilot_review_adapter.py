# -*- coding: utf-8 -*-
"""PR元数据和Copilot Review评论导入适配器。"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path
from typing import Any

from .common import now_iso, read_json, sha256_file, write_json


GITHUB_PR_RE = re.compile(r"^https?://github\.com/([^/]+)/([^/]+)/pull/(\d+)(?:/)?$", re.IGNORECASE)
SEVERITY_MAP = {
    "critical": "critical",
    "blocker": "critical",
    "high": "high",
    "error": "high",
    "medium": "medium",
    "warning": "medium",
    "low": "low",
    "info": "info",
}


def extract_requirement_ids(text: str, pattern: str) -> list[str]:
    """从PR标题、正文或评论中提取需求编号。"""
    try:
        return sorted(set(re.findall(pattern, text or "", flags=re.IGNORECASE)))
    except re.error:
        return []


def load_pr_metadata(*, pr_file: Path | None, pr_url: str | None, base_sha: str | None, head_sha: str | None) -> tuple[dict[str, Any] | None, str]:
    """读取PR元数据文件或生成最小元数据。"""
    if pr_file:
        try:
            payload = read_json(pr_file)
            if not isinstance(payload, dict):
                raise ValueError("PR元数据顶层必须是对象")
            payload.setdefault("provider", "file")
            payload.setdefault("base_sha", base_sha)
            payload.setdefault("head_sha", head_sha)
            return payload, ""
        except Exception as exc:
            return None, f"无法读取PR元数据：{exc}"
    if pr_url:
        match = GITHUB_PR_RE.match(pr_url)
        if not match:
            return {
                "provider": "unsupported-pr-url",
                "url": pr_url,
                "number": None,
                "title": "",
                "body": "",
                "base_sha": base_sha,
                "head_sha": head_sha,
            }, "当前PR平台不是GitHub；Copilot Review自动获取不适用，请提供导出的评论文件或PR元数据文件"
    return None, "未提供PR元数据"


def _github_json(url: str, token: str) -> Any:
    """通过GitHub REST API读取JSON。"""
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_github_pr(pr_url: str, *, base_sha: str | None, head_sha: str | None) -> tuple[dict[str, Any] | None, str]:
    """读取GitHub PR元数据、review和review comments。"""
    match = GITHUB_PR_RE.match(pr_url)
    if not match:
        return None, "PR地址不是GitHub Pull Request"
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        return None, "未配置GITHUB_TOKEN或GH_TOKEN，无法自动获取GitHub Copilot Review"
    owner, repo, number = match.groups()
    api_root = f"https://api.github.com/repos/{owner}/{repo}/pulls/{number}"
    try:
        pr = _github_json(api_root, token)
        reviews = _github_json(api_root + "/reviews", token)
        comments = _github_json(api_root + "/comments", token)
    except Exception as exc:
        return None, f"GitHub API读取失败：{type(exc).__name__}"
    return {
        "provider": "github-api",
        "url": pr_url,
        "number": int(number),
        "title": pr.get("title") or "",
        "body": pr.get("body") or "",
        "base_sha": (pr.get("base") or {}).get("sha") or base_sha,
        "head_sha": (pr.get("head") or {}).get("sha") or head_sha,
        "reviews": reviews,
        "comments": comments,
    }, ""


def _severity(value: Any, message: str) -> str:
    """规范化严重级别，缺少时默认medium。"""
    raw = str(value or "").strip().lower()
    if raw in SEVERITY_MAP:
        return SEVERITY_MAP[raw]
    lowered = message.lower()
    if any(word in lowered for word in ("critical", "p0", "blocker")):
        return "critical"
    if any(word in lowered for word in ("high", "p1", "security")):
        return "high"
    if any(word in lowered for word in ("low", "nit", "style")):
        return "low"
    return "medium"


def normalize_comments(payload: dict[str, Any] | list[Any], *, accepted: set[str]) -> list[dict[str, Any]]:
    """把文件或GitHub返回的评论转换为统一发现。"""
    if isinstance(payload, list):
        raw_comments = payload
    else:
        raw_comments = payload.get("comments") or payload.get("reviewComments") or []
        if not raw_comments and payload.get("reviews"):
            raw_comments = [
                {
                    "id": item.get("id"),
                    "body": item.get("body"),
                    "path": None,
                    "line": None,
                    "user": item.get("user"),
                }
                for item in payload.get("reviews", [])
                if "copilot" in str((item.get("user") or {}).get("login", "")).lower()
            ]

    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(raw_comments, start=1):
        if not isinstance(item, dict):
            continue
        user = str((item.get("user") or {}).get("login") or item.get("author") or item.get("source") or "copilot-review")
        message = str(item.get("body") or item.get("message") or item.get("comment") or "").strip()
        if not message:
            continue
        disposition = str(item.get("disposition") or "pending")
        severity = _severity(item.get("severity"), message)
        line_value = item.get("line") or item.get("original_line")
        try:
            line_value = int(line_value) if line_value is not None and line_value != "" else None
        except (TypeError, ValueError):
            line_value = None
        normalized.append(
            {
                "id": str(item.get("id") or f"COPILOT-{index:04d}"),
                "source": "copilot-review",
                "author": user,
                "severity": severity,
                "file": item.get("path") or item.get("file"),
                "line": line_value,
                "message": message,
                "status": "passed" if disposition in accepted else "unconfirmed",
                "disposition": disposition,
                "url": item.get("html_url") or item.get("url"),
            }
        )
    return normalized


def import_copilot_review(
    *,
    pr_metadata: dict[str, Any] | None,
    review_file: Path | None,
    pr_url: str | None,
    accepted_dispositions: list[str],
    requirement_pattern: str,
    raw_dir: Path,
    run_dir: Path,
) -> dict[str, Any]:
    """导入Copilot Review评论并生成pr-review.json。"""
    accepted = {str(item) for item in accepted_dispositions}
    payload: dict[str, Any] | list[Any] | None = None
    provider = "not_run"
    reason = ""
    source_file: str | None = None

    if review_file and review_file.exists():
        try:
            payload = read_json(review_file)
            provider = "file"
            source_file = str(review_file.resolve())
            if not isinstance(payload, (dict, list)):
                payload = None
                provider = "not_run"
                reason = "Copilot Review文件顶层必须是对象或数组"
        except Exception as exc:
            reason = f"Copilot Review文件读取失败：{exc}"
    elif review_file:
        reason = f"Copilot Review文件不存在：{review_file}"
    elif pr_url and GITHUB_PR_RE.match(pr_url):
        fetched, reason = fetch_github_pr(
            pr_url,
            base_sha=(pr_metadata or {}).get("base_sha"),
            head_sha=(pr_metadata or {}).get("head_sha"),
        )
        if fetched:
            payload = fetched
            provider = "github-api"
            pr_metadata = fetched
    elif pr_url:
        reason = "当前PR平台不是GitHub；可提供Copilot Review导出的JSON文件"
    else:
        reason = "当前为本地差异模式或未提供PR，Copilot Review无可审核对象"

    comments = normalize_comments(payload, accepted=accepted) if payload is not None else []
    pending = [item for item in comments if item["disposition"] not in accepted]
    high_pending = [item for item in pending if item["severity"] in {"critical", "high"}]
    if payload is None:
        status = "not_run"
    elif high_pending or pending:
        status = "unconfirmed"
    else:
        status = "passed"

    result = {
        "schema_version": "1.0",
        "provider": provider,
        "mode": "file" if provider == "file" else ("github-api" if provider == "github-api" else "not_run"),
        "status": status,
        "url": (pr_metadata or {}).get("url") or pr_url,
        "number": (pr_metadata or {}).get("number"),
        "title": (pr_metadata or {}).get("title"),
        "body": (pr_metadata or {}).get("body"),
        "base_sha": (pr_metadata or {}).get("base_sha"),
        "head_sha": (pr_metadata or {}).get("head_sha"),
        "requirement_ids": extract_requirement_ids(
            "\n".join(str((pr_metadata or {}).get(key) or "") for key in ("title", "body")),
            requirement_pattern,
        ),
        "fetched_at": now_iso(),
        "source_file": source_file,
        "comments": comments,
        "summary": {
            "total": len(comments),
            "pending": len(pending),
            "highPending": len(high_pending),
        },
        "reason": reason or None,
    }
    output = raw_dir / "pr-review.json"
    write_json(output, result)
    return {
        "status": status,
        "message": f"Copilot Review导入状态：{status}；评论 {len(comments)} 条，待处置 {len(pending)} 条",
        "payload": result,
        "evidence": [
            {
                "type": "pr-review",
                "path": str(output.relative_to(run_dir)).replace("\\", "/"),
                "sha256": sha256_file(output),
                "redacted": False,
                "description": "PR元数据和Copilot Review评论导入结果",
            }
        ],
    }