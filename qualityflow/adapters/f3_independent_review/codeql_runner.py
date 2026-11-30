# -*- coding: utf-8 -*-
"""本地Windows CodeQL CLI执行、SARIF解析和证据绑定。"""
from __future__ import annotations

import json
import os
import platform
import subprocess
from pathlib import Path
from typing import Any

from adapters.f2_pr_selfcheck.common import (
    find_executable,
    now_iso,
    run_command,
    sha256_file,
    write_json,
    write_text,
)
from adapters.f2_pr_selfcheck.git_adapter import current_branch, current_commit, worktree_fingerprint


LEVEL_MAP = {
    "error": "high",
    "warning": "medium",
    "note": "low",
    "none": "info",
}


def _uri_to_relative(value: str, repo_root: Path) -> str:
    """把SARIF URI转换为仓库相对路径。"""
    cleaned = str(value or "").replace("file:///", "").replace("file://", "").replace("\\", "/")
    try:
        path = Path(cleaned)
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except Exception:
        return cleaned


def _level_to_severity(level: str, properties: dict[str, Any] | None = None) -> str:
    """把SARIF级别或security-severity转换为统一严重级别。"""
    props = properties or {}
    security_score = props.get("security-severity")
    try:
        score = float(security_score)
    except (TypeError, ValueError):
        score = None
    if score is not None:
        if score >= 9.0:
            return "critical"
        if score >= 7.0:
            return "high"
        if score >= 4.0:
            return "medium"
        return "low"
    return LEVEL_MAP.get(str(level or "").lower(), "medium")


def parse_sarif(
    sarif: dict[str, Any],
    *,
    repo_root: Path,
    base_sha: str,
    head_sha: str,
    worktree_fingerprint_value: str | None,
) -> list[dict[str, Any]]:
    """解析SARIF 2.1.0并归一化为统一发现。"""
    if str(sarif.get("version") or "") != "2.1.0":
        raise ValueError("SARIF version必须为2.1.0")
    findings: list[dict[str, Any]] = []
    index = 0
    for run in sarif.get("runs", []) or []:
        driver = ((run.get("tool") or {}).get("driver") or {})
        rules = driver.get("rules") or []
        rule_by_index = {idx: rule for idx, rule in enumerate(rules) if isinstance(rule, dict)}
        rule_by_id = {str(rule.get("id")): rule for rule in rules if isinstance(rule, dict) and rule.get("id")}
        for result in run.get("results", []) or []:
            index += 1
            rule_id = str(result.get("ruleId") or "")
            rule = rule_by_id.get(rule_id) or rule_by_index.get(result.get("ruleIndex"), {}) or {}
            default_config = rule.get("defaultConfiguration", {}) or {}
            properties = {**(rule.get("properties", {}) or {}), **(result.get("properties", {}) or {})}
            level = str(result.get("level") or default_config.get("level") or "warning")
            locations = result.get("locations") or []
            physical = ((locations[0] if locations else {}).get("physicalLocation") or {})
            artifact = physical.get("artifactLocation", {}) or {}
            region = physical.get("region", {}) or {}
            message = ((result.get("message") or {}).get("text") or "").strip()
            findings.append(
                {
                    "id": str(result.get("fingerprint") or f"CODEQL-{index:04d}"),
                    "source": "codeql",
                    "provider": "local-codeql-cli",
                    "tool_version": str(driver.get("semanticVersion") or driver.get("version") or "unknown"),
                    "rule_id": rule_id,
                    "severity": _level_to_severity(level, properties),
                    "file": _uri_to_relative(str(artifact.get("uri") or ""), repo_root),
                    "line": int(region.get("startLine") or 0) or None,
                    "message": message,
                    "status": "unconfirmed",
                    "disposition": "pending",
                    "owner": None,
                    "due_at": None,
                    "evidence": None,
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "worktree_fingerprint": worktree_fingerprint_value,
                }
            )
    return findings


def _tool_version(executable: str, *, raw_dir: Path, env: dict[str, str]) -> tuple[str, dict[str, Any] | None]:
    """读取CodeQL CLI版本并保存命令记录。"""
    result = run_command(
        check_id="REV-009",
        executable=executable,
        args=["version", "--format=json"],
        cwd=raw_dir,
        env=env,
        timeout_sec=60,
        raw_dir=raw_dir,
        log_name="codeql-version.log",
    )
    command = result.to_dict()
    if not result.passed:
        return "", command
    try:
        payload = json.loads(result.stdout)
        return str(payload.get("version") or payload.get("semanticVersion") or ""), command
    except Exception:
        first = result.stdout.strip().splitlines()[0] if result.stdout.strip() else ""
        return first, command


def _process_text(command: list[str], *, cwd: Path, env: dict[str, str]) -> str:
    """执行只读版本命令并返回首行，不因版本采集失败中断主干检查。"""
    try:
        invocation = command
        if os.name == "nt" and command and command[0].lower().endswith((".cmd", ".bat")):
            invocation = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", subprocess.list2cmdline(command)]
        proc = subprocess.run(
            invocation,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        return output.splitlines()[0] if output else ""
    except Exception:
        return ""


def _runtime_versions(config: dict[str, Any], *, repo_root: Path, env: dict[str, str]) -> dict[str, str]:
    """采集Java、Maven和操作系统版本。"""
    java_home = str(env.get("JAVA_HOME") or "")
    java_exe = str(Path(java_home) / "bin" / ("java.exe" if os.name == "nt" else "java")) if java_home else "java"
    build = config.get("build", {}) or {}
    maven = str(build.get("executable") or "mvn")
    return {
        "java_version": _process_text([java_exe, "-version"], cwd=repo_root, env=env),
        "maven_version": _process_text([maven, "--version"], cwd=repo_root, env=env),
        "os_version": platform.platform(),
    }


def run_codeql(
    *,
    profile: dict[str, Any],
    manifest: dict[str, Any],
    repo_root: Path,
    raw_dir: Path,
    run_dir: Path,
    env: dict[str, str],
    preview: bool = False,
) -> dict[str, Any]:
    """执行本地CodeQL并生成可审计的SARIF和元数据证据。"""
    config = profile.get("codeql", {}) or {}
    started_at = now_iso()
    base_sha = str(manifest.get("base_commit") or manifest.get("commit") or "")
    expected_head = str(manifest.get("commit") or "")
    actual_head = current_commit(repo_root)
    fingerprint = worktree_fingerprint(repo_root, base_sha) if base_sha else {"status": "error", "fingerprint": None}
    fingerprint_value = fingerprint.get("fingerprint")
    try:
        branch = current_branch(repo_root)
    except Exception:
        branch = ""
    runtime_versions = _runtime_versions(config, repo_root=repo_root, env=env)
    dirty_reason = "worktree_dirty" if fingerprint.get("status") != "clean" else ""
    commit_reason = "manifest_commit_mismatch" if expected_head and actual_head != expected_head else ""
    common_metadata = {
        "change_id": manifest.get("change_id"),
        "run_id": manifest.get("run_id"),
        "base_sha": base_sha,
        "head_sha": expected_head,
        "actual_head_sha": actual_head,
        "git_branch": branch,
        "worktree_fingerprint": fingerprint_value,
        "worktree_status": fingerprint.get("status"),
        "codeql_version": None,
        "license_confirmed": bool(config.get("license_confirmed")),
        "license_status": config.get("license_status"),
        "license_confirmed_by": config.get("license_confirmed_by"),
        "license_confirmed_at": config.get("license_confirmed_at"),
        "license_product": config.get("license_product"),
        "license_scope": config.get("license_scope"),
        "license_basis": config.get("license_basis"),
        "license_valid_until": config.get("license_valid_until"),
        "license_evidence": config.get("license_evidence"),
        "license_terms_file": config.get("license_terms_file"),
        "license_terms_sha256": config.get("license_terms_sha256"),
        "query_suite": config.get("query_suite"),
        "query_pack_version": config.get("query_pack_version"),
        "java_version": runtime_versions["java_version"] or None,
        "maven_version": runtime_versions["maven_version"] or None,
        "os_version": runtime_versions["os_version"] or None,
        "source_root": str(Path(str(config.get("source_root") or repo_root)).resolve()),
        "database_path": None,
        "command": [],
        "started_at": started_at,
        "completed_at": None,
        "sarif_sha256": None,
        "usable_as_current_evidence": False,
        "reason": "",
    }

    if not bool(config.get("enabled")):
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "not_run", "CodeQL本地执行未启用", [], None)
    if not bool(config.get("license_confirmed")):
        common_metadata["reason"] = "codeql_license_not_confirmed"
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "not_run", "CodeQL私有仓库许可未确认，不得作为G3正式证据", [], None)
    required_license_fields = (
        "license_confirmed_by",
        "license_confirmed_at",
        "license_product",
        "license_scope",
        "license_basis",
        "license_valid_until",
        "license_evidence",
    )
    missing_license_fields = [
        name for name in required_license_fields if not str(config.get(name) or "").strip()
    ]
    if str(config.get("license_status") or "").strip() != "confirmed" or missing_license_fields:
        common_metadata["reason"] = "codeql_license_evidence_incomplete"
        return _finalize_codeql(
            raw_dir,
            run_dir,
            common_metadata,
            "error",
            f"CodeQL许可确认证据不完整：{missing_license_fields or ['license_status']}",
            [],
            None,
        )
    terms_file = str(config.get("license_terms_file") or "").strip()
    expected_terms_sha = str(config.get("license_terms_sha256") or "").strip().lower()
    if terms_file:
        terms_path = Path(terms_file)
        actual_terms_sha = sha256_file(terms_path).lower() if terms_path.is_file() else ""
        if not actual_terms_sha or (expected_terms_sha and actual_terms_sha != expected_terms_sha):
            common_metadata["reason"] = "codeql_license_terms_mismatch"
            return _finalize_codeql(raw_dir, run_dir, common_metadata, "error", "CodeQL许可条款文件缺失或哈希不一致", [], None)
    query_pack_version = str(config.get("query_pack_version") or "").strip()
    if bool(config.get("require_query_pack_version", True)) and (not query_pack_version or query_pack_version.startswith("待")):
        common_metadata["reason"] = "codeql_query_pack_version_missing"
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "error", "CodeQL查询包版本未固定，禁止放行", [], None)
    query_suite = str(config.get("query_suite") or "codeql/java-queries:codeql-suites/java-code-scanning.qls")
    if bool(config.get("require_query_pack_version", True)) and f"@{query_pack_version}" not in query_suite:
        common_metadata["reason"] = "codeql_query_suite_version_mismatch"
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "error", "CodeQL查询集未绑定已锁定的查询包版本", [], None)
    if dirty_reason and not preview:
        common_metadata["reason"] = dirty_reason
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "unconfirmed", "工作树不干净，只能使用--codeql-preview生成预览证据", [], None)
    if commit_reason and not preview:
        common_metadata["reason"] = commit_reason
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "unconfirmed", "当前HEAD与运行清单不一致，不能作为G3证据", [], None)

    executable = str(config.get("executable") or "codeql")
    resolved = find_executable(executable)
    if not resolved:
        common_metadata["reason"] = "codeql_cli_not_found"
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "error", f"未找到CodeQL CLI：{executable}", [], None)
    version, version_command = _tool_version(resolved, raw_dir=raw_dir, env=env)
    common_metadata["codeql_version"] = version or None
    if not version:
        common_metadata["reason"] = "codeql_version_unavailable"
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "error", "无法读取CodeQL CLI版本", [], version_command)

    database_name = str(config.get("database_name") or "codeql-db-java")
    database_path = raw_dir / database_name
    sarif_path = raw_dir / str(config.get("sarif_file") or "codeql-java.sarif")
    language = str(config.get("language") or "java")
    source_root = Path(str(config.get("source_root") or repo_root)).resolve()
    build = config.get("build", {}) or {}
    maven = str(build.get("executable") or "")
    build_args = [str(item) for item in build.get("args", []) or []]
    build_cwd = Path(str(build.get("cwd") or repo_root).replace("{repo_root}", str(repo_root))).resolve()
    build_command = subprocess.list2cmdline([maven, *build_args]) if maven else ""
    command_args = [
        "database",
        "create",
        str(database_path),
        f"--language={language}",
        f"--source-root={source_root}",
    ]
    if build_command:
        command_args.append(f"--command={build_command}")
    create_result = run_command(
        check_id="REV-009",
        executable=resolved,
        args=command_args,
        cwd=repo_root,
        env=env,
        timeout_sec=int(config.get("database_timeout_sec") or 1800),
        raw_dir=raw_dir,
        log_name="codeql-database-create.log",
    )
    common_metadata["command"].append(create_result.to_dict())
    common_metadata["database_path"] = str(database_path)
    common_metadata["sarif_path"] = str(sarif_path)
    if not create_result.passed:
        common_metadata["reason"] = "codeql_database_create_failed"
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "error", "CodeQL数据库创建失败", [], create_result.to_dict())

    analyze_result = run_command(
        check_id="REV-009",
        executable=resolved,
        args=["database", "analyze", str(database_path), query_suite, "--format=sarif-latest", f"--output={sarif_path}"],
        cwd=repo_root,
        env=env,
        timeout_sec=int(config.get("analysis_timeout_sec") or 1800),
        raw_dir=raw_dir,
        log_name="codeql-analyze.log",
    )
    common_metadata["command"].append(analyze_result.to_dict())
    if not analyze_result.passed or not sarif_path.exists():
        common_metadata["reason"] = "codeql_analysis_failed"
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "error", "CodeQL分析失败或未生成SARIF", [], analyze_result.to_dict())

    try:
        sarif = json.loads(sarif_path.read_text(encoding="utf-8"))
        findings = parse_sarif(
            sarif,
            repo_root=repo_root,
            base_sha=base_sha,
            head_sha=expected_head,
            worktree_fingerprint_value=str(fingerprint_value or ""),
        )
    except Exception as exc:
        common_metadata["reason"] = "codeql_sarif_invalid"
        return _finalize_codeql(raw_dir, run_dir, common_metadata, "error", f"SARIF解析失败：{exc}", [], analyze_result.to_dict())

    common_metadata["sarif_sha256"] = sha256_file(sarif_path)
    common_metadata["completed_at"] = now_iso()
    common_metadata["usable_as_current_evidence"] = not dirty_reason and not commit_reason
    common_metadata["reason"] = dirty_reason or commit_reason or ""
    blocking = {str(item).lower() for item in config.get("blocking_severities", ["critical", "high"]) or []}
    high_pending = [
        item for item in findings
        if str(item.get("severity") or "").lower() in blocking
        and str(item.get("disposition") or "pending") not in {"resolved", "false-positive", "duplicate", "accepted-risk"}
    ]
    if dirty_reason or commit_reason:
        status = "unconfirmed"
        message = "CodeQL已生成预览结果，但工作树或提交不满足正式证据条件"
    elif high_pending:
        status = "failed"
        message = f"CodeQL发现 {len(high_pending)} 项阻断级未处置问题"
    else:
        status = "passed"
        message = f"CodeQL完成，发现 {len(findings)} 项，无未处置阻断级问题"
    return _finalize_codeql(raw_dir, run_dir, common_metadata, status, message, findings, {"version": version_command, "create": create_result.to_dict(), "analyze": analyze_result.to_dict()})


def _finalize_codeql(
    raw_dir: Path,
    run_dir: Path,
    metadata: dict[str, Any],
    status: str,
    message: str,
    findings: list[dict[str, Any]],
    command: Any,
) -> dict[str, Any]:
    """写入SARIF、发现和元数据，并返回统一结果。"""
    metadata = dict(metadata)
    metadata["completed_at"] = metadata.get("completed_at") or now_iso()
    metadata["status"] = status
    metadata["message"] = message
    metadata["finding_count"] = len(findings)
    metadata_path = raw_dir / "codeql-metadata.json"
    findings_path = raw_dir / "codeql-findings.json"
    write_json(metadata_path, metadata)
    write_json(findings_path, findings)
    evidence_items = [
        {
            "type": "codeql-metadata",
            "path": metadata_path.relative_to(run_dir).as_posix(),
            "sha256": sha256_file(metadata_path),
            "redacted": False,
            "description": "CodeQL版本、提交、工作树指纹和SARIF摘要",
        },
        {
            "type": "codeql-findings",
            "path": findings_path.relative_to(run_dir).as_posix(),
            "sha256": sha256_file(findings_path),
            "redacted": False,
            "description": "CodeQL归一化发现",
        },
    ]
    sarif_path = Path(str(metadata.get("sarif_path") or raw_dir / "codeql-java.sarif"))
    if sarif_path.exists():
        evidence_items.append(
            {
                "type": "sarif",
                "path": sarif_path.relative_to(run_dir).as_posix(),
                "sha256": sha256_file(sarif_path),
                "redacted": False,
                "description": "CodeQL原始SARIF",
            }
        )
    for log_name in ("codeql-version.log", "codeql-database-create.log", "codeql-analyze.log"):
        log_path = raw_dir / log_name
        if log_path.exists():
            evidence_items.append(
                {
                    "type": "command-log",
                    "path": log_path.relative_to(run_dir).as_posix(),
                    "sha256": sha256_file(log_path),
                    "redacted": False,
                    "description": f"CodeQL命令日志：{log_name}",
                }
            )
    return {
        "status": status,
        "message": message,
        "findings": findings,
        "metadata": metadata,
        "command": command,
        "evidence": evidence_items,
    }
