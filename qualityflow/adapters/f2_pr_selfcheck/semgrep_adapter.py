# -*- coding: utf-8 -*-
"""Semgrep静态代码扫描、结果归一化和SARIF生成。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from .common import CommandResult, find_executable, now_iso, run_command, sha256_file, write_json


def _relative_path(value: str, repo_root: Path) -> str:
    """把Semgrep输出的绝对路径转换为仓库相对路径。"""
    path = Path(value)
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return value.replace("\\", "/")


def normalize_semgrep(payload: dict[str, Any], *, repo_root: Path) -> list[dict[str, Any]]:
    """把Semgrep JSON结果归一化为统一发现列表。"""
    findings: list[dict[str, Any]] = []
    for index, item in enumerate(payload.get("results", []) or [], start=1):
        extra = item.get("extra", {}) or {}
        start = item.get("start", {}) or {}
        end = item.get("end", {}) or {}
        severity = str(extra.get("severity") or "INFO").upper()
        findings.append(
            {
                "id": f"SEMGREP-{index:04d}",
                "source": "semgrep",
                "ruleId": str(item.get("check_id") or ""),
                "severity": severity,
                "file": _relative_path(str(item.get("path") or ""), repo_root),
                "line": int(start.get("line") or 0),
                "endLine": int(end.get("line") or start.get("line") or 0),
                "message": str(extra.get("message") or "").strip(),
                "status": "unconfirmed",
                "disposition": "pending",
                "metadata": extra.get("metadata", {}) or {},
            }
        )
    return findings


def findings_to_sarif(findings: Iterable[dict[str, Any]], *, semgrep_version: str | None = None) -> dict[str, Any]:
    """把统一发现转换为最小可用 SARIF 2.1.0。"""
    items = list(findings)
    rules: list[dict[str, Any]] = []
    rule_indexes: dict[str, int] = {}
    results: list[dict[str, Any]] = []
    for finding in items:
        rule_id = str(finding.get("ruleId") or "semgrep-rule")
        if rule_id not in rule_indexes:
            rule_indexes[rule_id] = len(rules)
            rules.append({"id": rule_id, "name": rule_id})
        results.append(
            {
                "ruleId": rule_id,
                "ruleIndex": rule_indexes[rule_id],
                "level": {"ERROR": "error", "WARNING": "warning", "INFO": "note"}.get(
                    str(finding.get("severity") or "INFO").upper(), "note"
                ),
                "message": {"text": str(finding.get("message") or "")},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": str(finding.get("file") or "")},
                            "region": {"startLine": int(finding.get("line") or 1)},
                        }
                    }
                ],
            }
        )
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "Semgrep",
                        "version": semgrep_version or "unknown",
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }


def run_semgrep(
    *,
    profile: dict[str, Any],
    repo_root: Path,
    raw_dir: Path,
    run_dir: Path,
    changed_files: list[str],
    env: dict[str, str],
    scan_full: bool = False,
) -> dict[str, Any]:
    """执行Semgrep并保存原始JSON、SARIF和统一发现。"""
    config = profile.get("semgrep", {}) or {}
    executable = str(config.get("executable") or "semgrep")
    resolved = find_executable(executable)
    if not resolved:
        return {
            "status": "error",
            "message": "Semgrep 未安装或不可执行，阶段3不得判定为通过",
            "findings": [],
            "command": None,
            "evidence": [],
        }

    if scan_full or str(config.get("scan_mode") or "") == "configured-targets":
        targets = [str(repo_root / item) for item in config.get("targets", [])]
    else:
        target_roots = [str(repo_root / item) for item in config.get("targets", [])]
        targets = []
        for rel in changed_files:
            absolute = str((repo_root / rel).resolve())
            if any(absolute == root or absolute.startswith(root.rstrip("\\/") + "\\") or absolute.startswith(root.rstrip("/") + "/") for root in target_roots):
                targets.append(absolute)
    targets = sorted({item for item in targets if Path(item).exists()})
    if not targets:
        return {
            "status": "not_run",
            "message": "没有可扫描的订单或寄送变更文件",
            "findings": [],
            "command": None,
            "evidence": [],
        }

    args: list[str] = ["scan", "--json", "--metrics=off"]
    for config_id in config.get("configs", []) or []:
        args.extend(["--config", str(config_id)])
    args.extend(targets)

    result: CommandResult = run_command(
        check_id="SEC-002",
        executable=resolved,
        args=args,
        cwd=repo_root,
        env=env,
        timeout_sec=int(config.get("timeout_sec") or 900),
        raw_dir=raw_dir,
        log_name="semgrep-command.log",
    )

    payload: dict[str, Any] | None = None
    parse_error = ""
    if result.stdout.strip():
        try:
            payload = json.loads(result.stdout)
        except Exception as exc:
            parse_error = f"Semgrep JSON解析失败：{exc}"

    if payload is not None and not isinstance(payload, dict):
        payload = None
        parse_error = "Semgrep JSON顶层必须是对象"

    actual_version = str(payload.get("version") or "") if payload is not None else ""
    expected_version = str(config.get("expected_version") or "").strip()
    version_mismatch = bool(expected_version and actual_version != expected_version)
    if payload is None:
        status = "error"
        findings: list[dict[str, Any]] = []
        message = result.error or parse_error or "Semgrep未返回可解析JSON"
    else:
        findings = normalize_semgrep(payload, repo_root=repo_root)
        blocking = {str(item).upper() for item in config.get("blocking_severities", ["ERROR"])}
        has_blocking = any(str(item.get("severity") or "").upper() in blocking for item in findings)
        pending_other = any(
            str(item.get("severity") or "").upper() not in blocking
            and str(item.get("disposition") or "pending") == "pending"
            for item in findings
        )
        scan_errors = payload.get("errors") or []
        execution_failed = bool(scan_errors) or (not result.passed and not findings)
        if version_mismatch:
            status = "error"
        elif has_blocking:
            status = "failed"
        elif execution_failed:
            status = "error"
        elif pending_other:
            status = "unconfirmed"
        else:
            status = "passed"
        if version_mismatch:
            message = f"Semgrep版本不匹配：要求 {expected_version}，实际 {actual_version or '未知'}"
        elif execution_failed and not has_blocking:
            message = "Semgrep执行失败；请查看命令日志和原始错误"
        else:
            message = f"Semgrep完成，发现 {len(findings)} 项，阻断级别 {sorted(blocking)}"

    semgrep_json = raw_dir / "semgrep.json"
    sarif_path = raw_dir / "semgrep.sarif"
    write_json(semgrep_json, payload or {"results": [], "errors": [{"message": message}], "rawCommand": result.to_dict()})
    write_json(sarif_path, findings_to_sarif(findings, semgrep_version=actual_version or None))
    write_json(raw_dir / "semgrep-findings.json", findings)

    evidence_items: list[dict[str, Any]] = []
    if result.log_path:
        command_log = Path(result.log_path).resolve()
        if command_log.exists():
            evidence_items.append(
                {
                    "type": "command-log",
                    "path": str(command_log.relative_to(run_dir)).replace("\\", "/"),
                    "sha256": sha256_file(command_log),
                    "redacted": False,
                    "description": "Semgrep命令、退出码和原始输出日志",
                }
            )
    evidence_items.extend([
        {
            "type": "semgrep-json",
            "path": str(semgrep_json.relative_to(run_dir)).replace("\\", "/"),
            "sha256": sha256_file(semgrep_json),
            "redacted": False,
            "description": "Semgrep原始JSON结果",
        },
        {
            "type": "sarif",
            "path": str(sarif_path.relative_to(run_dir)).replace("\\", "/"),
            "sha256": sha256_file(sarif_path),
            "redacted": False,
            "description": "Semgrep发现转换后的SARIF",
        },
    ])
    return {
        "status": status,
        "message": message,
        "findings": findings,
        "command": result.to_dict(),
        "evidence": evidence_items,
        "completedAt": now_iso(),
    }