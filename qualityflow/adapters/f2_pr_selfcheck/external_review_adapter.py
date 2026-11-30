# -*- coding: utf-8 -*-
"""外部AI评审结果导入、归一化和处置状态判定。

支持CodeRabbit与CNB CodeBuddy导出的通用JSON，不绑定任何在线平台API。
所有外部评审结果只作为配置化辅助证据，不能替代F3独立评审。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .common import now_iso, read_json, sha256_file, write_json
from .coderabbit_adapter import run_coderabbit_cli
from .pr_metadata_adapter import extract_requirement_ids


PROVIDER_ALIASES = {
    "coderabbit": "coderabbit",
    "code-rabbit": "coderabbit",
    "cnb-codebuddy": "cnb-codebuddy",
    "codebuddy": "cnb-codebuddy",
    "cnb_codebuddy": "cnb-codebuddy",
}
DEFAULT_CLOSED_DISPOSITIONS = {"resolved", "false-positive", "duplicate", "accepted-risk"}
SEVERITY_MAP = {
    "critical": "critical",
    "blocker": "critical",
    "p0": "critical",
    "high": "high",
    "error": "high",
    "p1": "high",
    "medium": "medium",
    "warning": "medium",
    "p2": "medium",
    "low": "low",
    "info": "info",
    "note": "info",
    "p3": "info",
}


def normalize_provider(value: Any) -> str:
    """把评审来源统一为配置支持的提供商名称。"""
    raw = str(value or "").strip().lower()
    return PROVIDER_ALIASES.get(raw, raw)


def _severity(value: Any, message: str) -> str:
    """规范化严重级别，未知时默认medium。"""
    raw = str(value or "").strip().lower()
    if raw in SEVERITY_MAP:
        return SEVERITY_MAP[raw]
    lowered = message.lower()
    if any(word in lowered for word in ("critical", "blocker", "p0")):
        return "critical"
    if any(word in lowered for word in ("high", "security", "p1")):
        return "high"
    if any(word in lowered for word in ("low", "nit", "style", "p3")):
        return "low"
    return "medium"


def _extract_items(payload: Any) -> tuple[list[dict[str, Any]], bool]:
    """兼容列表、comments、findings和reviews，并返回结构是否被识别。"""
    recognized = False
    if isinstance(payload, list):
        source = payload
        recognized = True
    elif isinstance(payload, dict):
        keys = ("comments", "reviewComments", "findings", "issues", "reviews")
        recognized = any(key in payload for key in keys) or isinstance(payload.get("review"), dict)
        source = next((payload.get(key) for key in keys if key in payload), None)
        if source is None and isinstance(payload.get("review"), dict):
            source = payload["review"].get("comments")
            if source is None:
                source = payload["review"].get("findings")
        source = source or []
    else:
        source = []
    items = [item for item in source if isinstance(item, dict)] if isinstance(source, list) else []
    return items, recognized


def normalize_external_review(
    payload: Any,
    *,
    provider: str,
    accepted_dispositions: set[str],
    closed_dispositions: set[str],
    context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """把CodeRabbit或CNB CodeBuddy结果转换为统一发现。"""
    source_provider = normalize_provider(provider)
    normalized: list[dict[str, Any]] = []
    context = context or {}
    items, _ = _extract_items(payload)
    for index, item in enumerate(items, start=1):
        message = str(
            item.get("message")
            or item.get("body")
            or item.get("comment")
            or item.get("description")
            or ""
        ).strip()
        disposition = str(item.get("disposition") or item.get("resolution") or "pending").strip().lower()
        if disposition not in accepted_dispositions:
            disposition = "pending"
        location = item.get("location") if isinstance(item.get("location"), dict) else {}
        start = item.get("start") if isinstance(item.get("start"), dict) else {}
        line_value = item.get("line") or location.get("line") or start.get("line") or 0
        try:
            line_number = int(line_value or 0)
        except (TypeError, ValueError):
            line_number = 0
        finding_id = str(item.get("id") or item.get("fingerprint") or f"{source_provider.upper()}-{index:04d}")
        rule_id = str(
            item.get("ruleId")
            or item.get("rule_id")
            or item.get("check_name")
            or item.get("category")
            or ""
        )
        closed = disposition in closed_dispositions
        normalized.append(
            {
                "id": finding_id,
                "source": source_provider,
                "provider": source_provider,
                "tool_version": str(item.get("toolVersion") or item.get("tool_version") or context.get("tool_version") or "configured"),
                "rule_id": rule_id,
                "severity": _severity(item.get("severity") or item.get("level"), message),
                "file": item.get("file") or item.get("path") or item.get("filename") or location.get("path") or None,
                "line": line_number or None,
                "message": message,
                "status": "passed" if closed else "unconfirmed",
                "disposition": disposition,
                "owner": item.get("owner"),
                "due_at": item.get("due_at") or item.get("dueAt"),
                "evidence": item.get("evidence"),
                "base_sha": context.get("base_sha"),
                "head_sha": context.get("head_sha"),
                "worktree_fingerprint": context.get("worktree_fingerprint"),
            }
        )
    return normalized


def _payload_summary(findings: list[dict[str, Any]], closed_dispositions: set[str]) -> dict[str, int]:
    """统计外部评审发现和待处置数量。"""
    pending = [item for item in findings if str(item.get("disposition") or "pending") not in closed_dispositions]
    return {
        "total": len(findings),
        "pending": len(pending),
        "highPending": sum(1 for item in pending if str(item.get("severity") or "").lower() in {"critical", "high"}),
    }


def _read_review_payload(review_file: Path | None) -> tuple[Any | None, str]:
    """读取外部评审文件，非法结构返回明确原因。"""
    if not review_file:
        return None, ""
    if not review_file.exists():
        return None, f"外部评审文件不存在：{review_file}"
    try:
        payload = read_json(review_file)
    except Exception as exc:
        return None, f"外部评审文件读取失败：{exc}"
    if not isinstance(payload, (dict, list)):
        return None, "外部评审文件顶层必须是对象或数组"
    items, recognized = _extract_items(payload)
    if not recognized:
        return None, "外部评审文件未包含可识别的comments、findings或reviews"
    return payload, ""


def import_external_review(
    *,
    pr_metadata: dict[str, Any] | None,
    review_file: Path | None,
    provider: str | None,
    config: dict[str, Any],
    repo_root: Path,
    raw_dir: Path,
    run_dir: Path,
    env: dict[str, str],
) -> dict[str, Any]:
    """导入文件或按配置执行CodeRabbit CLI，并输出统一外部评审结果。"""
    accepted = {str(item).lower() for item in config.get("accepted_dispositions", []) or []}
    if not accepted:
        accepted = {"valid", "false-positive", "duplicate", "resolved", "confirmed", "accepted-risk", "pending"}
    closed = {str(item).lower() for item in config.get("closed_dispositions", []) or []}
    if not closed:
        closed = set(DEFAULT_CLOSED_DISPOSITIONS)
    selected_provider = normalize_provider(provider or config.get("default_provider") or "coderabbit")
    supported = {normalize_provider(item) for item in config.get("providers", []) or []}
    if supported and selected_provider not in supported:
        return _result("error", f"外部评审来源不受配置支持：{selected_provider}", raw_dir, run_dir, selected_provider)

    payload: Any | None = None
    mode = "not_run"
    source_file: Path | None = review_file
    reason = ""
    command: dict[str, Any] | None = None
    command_log: Path | None = None

    if review_file:
        mode = "file"
        payload, reason = _read_review_payload(review_file)
        if payload is None:
            status = "not_run" if "不存在" in reason or "顶层" in reason else "error"
            return _result(status, reason, raw_dir, run_dir, selected_provider, mode=mode, source_file=source_file, command=command)
        if isinstance(payload, dict):
            selected_provider = normalize_provider(payload.get("provider") or selected_provider)
    else:
        cli = config.get("cli", {}) or {}
        if not bool(cli.get("enabled")):
            return _result(
                "not_run",
                "未提供外部评审文件，且配置中的外部评审CLI未启用",
                raw_dir,
                run_dir,
                selected_provider,
                mode="not_run",
            )
        cli_provider = normalize_provider(cli.get("provider") or selected_provider)
        if cli_provider != "coderabbit":
            return _result("error", "当前仅内置CodeRabbit CLI调用；CNB CodeBuddy请使用文件导入", raw_dir, run_dir, cli_provider)
        cli_payload, cli_reason, cli_command, cli_log = run_coderabbit_cli(
            config=cli,
            repo_root=repo_root,
            raw_dir=raw_dir,
            env=env,
        )
        selected_provider = cli_provider
        mode = "cli"
        payload = cli_payload
        reason = cli_reason
        command = cli_command
        command_log = cli_log
        if payload is None:
            return _result(
                "error",
                reason or "CodeRabbit CLI未返回可解析JSON",
                raw_dir,
                run_dir,
                selected_provider,
                mode=mode,
                command=command,
                command_log=command_log,
            )

    if isinstance(payload, dict):
        title = payload.get("title") or (pr_metadata or {}).get("title")
        body = payload.get("body") or payload.get("description") or (pr_metadata or {}).get("body") or ""
        url = payload.get("url") or (pr_metadata or {}).get("url")
        base_sha = payload.get("base_sha") or (pr_metadata or {}).get("base_sha")
        head_sha = payload.get("head_sha") or (pr_metadata or {}).get("head_sha")
        tool_version = payload.get("toolVersion") or payload.get("tool_version") or configuration_value(config, "tool_version")
        requirement_ids = payload.get("requirement_ids") or []
    else:
        title = (pr_metadata or {}).get("title")
        body = (pr_metadata or {}).get("body") or ""
        url = (pr_metadata or {}).get("url")
        base_sha = (pr_metadata or {}).get("base_sha")
        head_sha = (pr_metadata or {}).get("head_sha")
        tool_version = configuration_value(config, "tool_version")
        requirement_ids = []

    pattern = str(config.get("requirement_id_pattern") or r"(?:FEAT|ORD|D-ORD)-[A-Za-z0-9-]+")
    requirement_ids = sorted(set(requirement_ids) | set(extract_requirement_ids(f"{title}\n{body}", pattern)))
    findings = normalize_external_review(
        payload,
        provider=selected_provider,
        accepted_dispositions=accepted,
        closed_dispositions=closed,
        context={
            "tool_version": tool_version,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "worktree_fingerprint": config.get("worktree_fingerprint"),
        },
    )
    summary = _payload_summary(findings, closed)
    status = "passed" if summary["pending"] == 0 else "unconfirmed"
    message = (
        f"外部评审已导入：{selected_provider}，发现 {summary['total']} 条，待处置 {summary['pending']} 条"
        if status != "passed"
        else f"外部评审发现已全部处置：{selected_provider}，共 {summary['total']} 条"
    )
    result_payload = {
        "schema_version": "1.0",
        "provider": selected_provider,
        "mode": mode,
        "status": status,
        "url": url,
        "number": (pr_metadata or {}).get("number"),
        "title": title,
        "body": body,
        "base_sha": base_sha,
        "head_sha": head_sha,
        "requirement_ids": requirement_ids,
        "fetched_at": now_iso(),
        "source_file": str(source_file) if source_file else None,
        "comments": findings,
        "summary": summary,
        "reason": reason or None,
        "tool_version": tool_version,
        "command_log": str(command_log) if command_log else None,
    }
    output = raw_dir / "external-review.json"
    write_json(output, result_payload)
    evidence_items = [_evidence(output, run_dir, "外部评审归一化结果", "external-review")]
    if command_log and command_log.exists():
        evidence_items.append(_evidence(command_log, run_dir, "CodeRabbit CLI命令日志", "command-log"))
    return {
        "status": status,
        "message": message,
        "payload": result_payload,
        "findings": findings,
        "evidence": evidence_items,
    }


def configuration_value(config: dict[str, Any], key: str) -> Any:
    """读取配置值并返回可序列化结果。"""
    return config.get(key)


def _evidence(path: Path, run_dir: Path, description: str, evidence_type: str) -> dict[str, Any]:
    """构造运行目录相对证据对象。"""
    return {
        "type": evidence_type,
        "path": str(path.resolve().relative_to(run_dir.resolve())).replace("\\", "/"),
        "sha256": sha256_file(path),
        "redacted": False,
        "description": description,
    }


def _result(
    status: str,
    message: str,
    raw_dir: Path,
    run_dir: Path,
    provider: str,
    *,
    mode: str = "not_run",
    source_file: Path | None = None,
    command: dict[str, Any] | None = None,
    command_log: Path | None = None,
) -> dict[str, Any]:
    """写入非成功导入结果，绝不把工具错误伪装成通过。"""
    payload = {
        "schema_version": "1.0",
        "provider": provider,
        "mode": mode,
        "status": status,
        "url": None,
        "number": None,
        "title": None,
        "body": None,
        "base_sha": None,
        "head_sha": None,
        "requirement_ids": [],
        "fetched_at": now_iso(),
        "source_file": str(source_file) if source_file else None,
        "comments": [],
        "summary": {"total": 0, "pending": 0, "highPending": 0},
        "reason": message,
        "command": command,
    }
    output = raw_dir / "external-review.json"
    write_json(output, payload)
    evidence_items = [_evidence(output, run_dir, "外部评审导入状态", "external-review")]
    if command_log and command_log.exists():
        evidence_items.append(_evidence(command_log, run_dir, "CodeRabbit CLI命令日志", "command-log"))
    return {"status": status, "message": message, "payload": payload, "findings": [], "evidence": evidence_items}
