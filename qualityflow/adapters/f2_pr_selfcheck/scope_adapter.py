# -*- coding: utf-8 -*-
"""PR范围、需求追溯和禁止路径检查。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .common import any_match, now_iso, sha256_file, write_json
from .copilot_review_adapter import extract_requirement_ids


def check_scope(
    *,
    profile: dict[str, Any],
    changed_files: list[str],
    pr_metadata: dict[str, Any] | None,
    mode: str,
    raw_dir: Path,
    run_dir: Path,
    remote_urls: list[str] | None = None,
) -> dict[str, Any]:
    """校验PR差异范围、需求编号和PR描述。"""
    scope = profile.get("scope", {}) or {}
    repo = profile.get("repository", {}) or {}
    allowed = list(scope.get("allowed_paths", []) or [])
    forbidden = list(scope.get("forbidden_paths", []) or [])
    errors: list[str] = []

    if not changed_files and not scope.get("allow_empty_diff", False):
        errors.append("差异为空")
    for rel in changed_files:
        if any_match(rel, forbidden):
            errors.append(f"命中禁止路径：{rel}")
        if allowed and not any_match(rel, allowed):
            errors.append(f"不在允许路径内：{rel}")

    expected_host = str(repo.get("expected_remote_host") or "").strip().lower()
    normalized_remotes = [str(item).lower() for item in (remote_urls or []) if str(item).strip()]
    if expected_host and not any(expected_host in item for item in normalized_remotes):
        errors.append(f"当前Git远端未匹配配置要求：{expected_host}")

    requirement_ids: list[str] = []
    if pr_metadata:
        requirement_ids = extract_requirement_ids(
            "\n".join(str(pr_metadata.get(key) or "") for key in ("title", "body", "description")),
            str(repo.get("requirement_id_pattern") or r"FEAT-\d+"),
        )
    if scope.get("require_requirement_id", True) and not requirement_ids:
        errors.append("未从PR标题、正文或元数据中识别到需求编号")
    if mode == "pull-request" and scope.get("require_pr_description", True):
        if not pr_metadata:
            errors.append("PR元数据缺失")
        else:
            title = str(pr_metadata.get("title") or "").strip()
            body = str(pr_metadata.get("body") or pr_metadata.get("description") or "").strip()
            if not title and not body:
                errors.append("PR标题和正文均为空")

    status = "failed" if errors else "passed"
    payload = {
        "schemaVersion": "1.0",
        "completedAt": now_iso(),
        "status": status,
        "mode": mode,
        "changedFiles": changed_files,
        "changedFileCount": len(changed_files),
        "requirementIds": requirement_ids,
        "prMetadataPresent": pr_metadata is not None,
        "expectedRemoteHost": expected_host or None,
        "remoteUrls": normalized_remotes,
        "errors": errors,
    }
    output = raw_dir / "scope-check.json"
    write_json(output, payload)
    return {
        "status": status,
        "message": "PR范围与需求追溯检查通过" if status == "passed" else "；".join(errors),
        "requirement_ids": requirement_ids,
        "findings": [
            {
                "id": f"SCOPE-{index:04d}",
                "source": "scope-check",
                "severity": "ERROR",
                "message": message,
                "status": "failed",
            }
            for index, message in enumerate(errors, start=1)
        ],
        "evidence": [
            {
                "type": "scope-check",
                "path": str(output.relative_to(run_dir)).replace("\\", "/"),
                "sha256": sha256_file(output),
                "redacted": False,
                "description": "PR范围、需求编号和禁止路径检查结果",
            }
        ],
    }