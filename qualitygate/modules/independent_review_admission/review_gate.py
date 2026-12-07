#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用独立评审与合并准入：单次运行自包含，不读取任何上游流程结果。"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from functools import reduce
from pathlib import Path
from typing import Any


CLOSED = {"resolved", "false-positive", "duplicate", "accepted-risk"}
SEVERITIES = {"critical", "high", "medium", "low", "info"}


def now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def iso_now() -> str:
    return now().isoformat(timespec="seconds")


def parse_time(value: Any, label: str) -> datetime:
    text = str(value or "").strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("必须包含时区")
        return parsed
    except Exception as exc:
        raise ValueError(f"{label}必须是带时区的 ISO 8601 时间") from exc


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def git(repo: Path, *args: str) -> str:
    # Windows/Git 默认会把非 ASCII 路径输出成带双引号的八进制转义，后续 fnmatch
    # 会因此把真实位于允许范围内的中文/日文路径误判为越权。统一关闭 quotePath。
    proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode:
        raise RuntimeError(f"Git 命令失败（{' '.join(args)}）：{proc.stderr.strip()}")
    return proc.stdout.strip()


def worktree_fingerprint(repo: Path, base_ref: str) -> str:
    proc = subprocess.run(["git", "diff", "--binary", base_ref], cwd=repo, capture_output=True, check=False)
    if proc.returncode:
        raise RuntimeError(f"无法读取相对 {base_ref} 的工作树差异")
    sha = hashlib.sha256(b"DIFF\0" + proc.stdout + b"\0UNTRACKED\0")
    for name in git(repo, "ls-files", "--others", "--exclude-standard").splitlines():
        path = repo / name
        if path.is_file() and not any(part in {".git", "node_modules", "dist", "target"} for part in path.parts):
            sha.update(name.replace("\\", "/").encode("utf-8"))
            sha.update(bytes.fromhex(digest(path)))
    return sha.hexdigest()


def list_changed_files(repo: Path, base_ref: str, head_ref: str | None, mode: str) -> list[str]:
    if mode == "pull-request":
        names = git(repo, "diff", "--name-only", f"{base_ref}...{head_ref}").splitlines()
    else:
        names = git(repo, "diff", "--name-only", base_ref).splitlines()
        names.extend(git(repo, "ls-files", "--others", "--exclude-standard").splitlines())
    return sorted({name.replace("\\", "/").strip() for name in names if name.strip()})


def match(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern.replace("\\", "/")) for pattern in patterns)


def normalize_sarif_path(path: Any) -> str:
    normalized = str(path or "").replace("\\", "/").strip()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def sarif_location_path(location: Any) -> str:
    if not isinstance(location, dict):
        return ""
    physical = location.get("physicalLocation", {})
    if not isinstance(physical, dict):
        return ""
    artifact = physical.get("artifactLocation", {})
    if not isinstance(artifact, dict):
        return ""
    return normalize_sarif_path(artifact.get("uri"))


def sarif_result_paths(result: dict[str, Any]) -> set[str]:
    paths: set[str] = set()
    for location in result.get("locations", []) if isinstance(result.get("locations"), list) else []:
        path = sarif_location_path(location)
        if path:
            paths.add(path)
    for location in result.get("relatedLocations", []) if isinstance(result.get("relatedLocations"), list) else []:
        path = sarif_location_path(location)
        if path:
            paths.add(path)
    for code_flow in result.get("codeFlows", []) if isinstance(result.get("codeFlows"), list) else []:
        if not isinstance(code_flow, dict):
            continue
        for thread_flow in code_flow.get("threadFlows", []) if isinstance(code_flow.get("threadFlows"), list) else []:
            if not isinstance(thread_flow, dict):
                continue
            for flow_location in thread_flow.get("locations", []) if isinstance(thread_flow.get("locations"), list) else []:
                path = sarif_location_path(flow_location.get("location") if isinstance(flow_location, dict) else None)
                if path:
                    paths.add(path)
    return paths


def evidence(path: Path, output: Path, label: str) -> dict[str, Any]:
    return {"path": path.resolve().relative_to(output.resolve()).as_posix(), "sha256": digest(path), "description": label}


def check(check_id: str, title: str, status: str, message: str, *, required: bool = True, proofs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "id": check_id,
        "title": title,
        "status": status,
        "required": required,
        "severity": "blocking" if required else "advisory",
        "message": message,
        "checked_at": iso_now(),
        "evidence": proofs or [],
    }


def validate_checklist(payload: Any, *, expected_reviewer: str, author: str, required_ids: list[str], allow_na: bool) -> tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    errors: list[str] = []
    findings: list[dict[str, Any]] = []
    if not isinstance(payload, dict):
        return ["评审检查单必须是 JSON 对象"], [], []
    if payload.get("schema_version") != "1.0":
        errors.append("schema_version 必须为 1.0")
    if str(payload.get("reviewer") or "").strip() != expected_reviewer:
        errors.append("检查单评审人必须与本次评审人一致")
    if str(payload.get("author") or "").strip() != author:
        errors.append("检查单作者必须与本次实现作者一致")
    if expected_reviewer == author:
        errors.append("独立评审人不能是实现作者")
    try:
        parse_time(payload.get("reviewed_at"), "reviewed_at")
    except ValueError as exc:
        errors.append(str(exc))

    items = payload.get("checklist")
    if not isinstance(items, list):
        errors.append("checklist 必须是数组")
        items = []
    by_id = {str(item.get("id")): item for item in items if isinstance(item, dict)}
    normalized: list[dict[str, Any]] = []
    for item_id in required_ids:
        item = by_id.get(item_id)
        if not item:
            errors.append(f"缺少必需评审项：{item_id}")
            normalized.append({"id": item_id, "status": "failed", "message": "缺少评审项"})
            continue
        result = str(item.get("result") or "")
        note = str(item.get("note") or "").strip()
        if result not in {"passed", "failed", "not_applicable"}:
            errors.append(f"评审项 {item_id} 的结果无效")
        elif result == "failed":
            errors.append(f"评审项未通过：{item_id}")
        elif result == "not_applicable" and not allow_na:
            errors.append(f"评审项不允许标记为不适用：{item_id}")
        if not note:
            errors.append(f"评审项缺少依据：{item_id}")
        normalized.append({"id": item_id, "status": "passed" if result in {"passed", "not_applicable"} and note else "failed", "message": note or "未提供评审依据"})

    raw_findings = payload.get("findings", [])
    if not isinstance(raw_findings, list):
        errors.append("findings 必须是数组")
        raw_findings = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_findings, 1):
        if not isinstance(raw, dict):
            errors.append(f"发现项 #{index} 必须是对象")
            continue
        finding_id = str(raw.get("id") or f"FIND-{index:04d}")
        severity = str(raw.get("severity") or "").lower()
        disposition = str(raw.get("disposition") or "open").lower()
        if finding_id in seen:
            errors.append(f"发现编号重复：{finding_id}")
        seen.add(finding_id)
        if severity not in SEVERITIES:
            errors.append(f"发现 {finding_id} 的严重级别无效")
        if disposition not in CLOSED | {"open", "in_progress", "pending"}:
            errors.append(f"发现 {finding_id} 的处置状态无效")
        if disposition not in CLOSED and (not str(raw.get("owner") or "").strip() or not str(raw.get("due_at") or "").strip()):
            errors.append(f"未关闭发现 {finding_id} 必须填写责任人和期限")
        if disposition not in CLOSED and severity in {"critical", "high"}:
            errors.append(f"存在未关闭的高危发现：{finding_id}")
        findings.append({
            "id": finding_id,
            "severity": severity,
            "disposition": disposition,
            "title": str(raw.get("title") or ""),
            "description": str(raw.get("description") or ""),
            "file": raw.get("file"),
            "line": raw.get("line"),
            "owner": raw.get("owner"),
            "due_at": raw.get("due_at"),
            "evidence": raw.get("evidence"),
        })
    return errors, normalized, findings


def validate_decision(payload: Any, *, reviewer: str, author: str, approver: str) -> tuple[list[str], str, dict[str, Any]]:
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["准入裁定必须是 JSON 对象"], "block", {}
    if payload.get("schema_version") != "1.0":
        errors.append("裁定 schema_version 必须为 1.0")
    if str(payload.get("reviewer") or "").strip() != reviewer:
        errors.append("裁定评审人与本次评审人不一致")
    if str(payload.get("approver") or "").strip() != approver or not approver:
        errors.append("裁定审批人与命令行指定审批人不一致或为空")
    if approver == author:
        errors.append("实现作者不能作为合并准入审批人")
    try:
        parse_time(payload.get("decided_at"), "decided_at")
    except ValueError as exc:
        errors.append(str(exc))
    requested = str(payload.get("decision") or "").lower()
    if requested not in {"allow", "conditional", "block"}:
        errors.append("decision 必须为 allow、conditional 或 block")
        requested = "block"
    if not str(payload.get("rationale") or "").strip():
        errors.append("裁定理由不能为空")
    if not str(payload.get("merge_recommendation") or "").strip():
        errors.append("合并建议不能为空")
    if requested == "conditional":
        if not str(payload.get("exception_id") or "").strip():
            errors.append("条件准入必须提供 exception_id")
        if not payload.get("conditions"):
            errors.append("条件准入必须列出条件")
        if not payload.get("residual_risks"):
            errors.append("条件准入必须列出残余风险")
        try:
            expiry = parse_time(payload.get("expires_at"), "expires_at")
            if expiry <= now():
                errors.append("条件准入到期时间必须晚于当前时间")
        except ValueError as exc:
            errors.append(str(exc))
    elif requested == "allow" and (payload.get("conditions") or payload.get("residual_risks")):
        errors.append("含有条件或残余风险时不能使用无条件 allow，应选择 conditional")
    return errors, requested, payload


def run_automated_checks(config: dict[str, Any], repo: Path, base: str, head: str | None, raw_dir: Path, output: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    checks: list[dict[str, Any]] = []
    commands: list[dict[str, Any]] = []
    for spec in config.get("automated_checks", []):
        if not isinstance(spec, dict):
            checks.append(check("CONFIG-CHECK", "自动检查配置", "error", "自动检查项必须是对象"))
            continue
        check_id = str(spec.get("id") or "AUTO-CHECK")
        title = str(spec.get("title") or check_id)
        required = bool(spec.get("required", True))
        command = spec.get("command")
        if not isinstance(command, list) or not command or not all(isinstance(arg, str) for arg in command):
            checks.append(check(check_id, title, "error", "command 必须是非空字符串数组；不经 shell 执行", required=required))
            continue
        substitutions = {"{repo_root}": str(repo), "{base_ref}": base, "{head_ref}": head or ""}
        argv = [reduce(lambda text, pair: text.replace(pair[0], pair[1]), substitutions.items(), arg) for arg in command]
        cwd_text = str(spec.get("cwd") or "{repo_root}").replace("{repo_root}", str(repo))
        cwd = Path(cwd_text)
        if not cwd.is_absolute():
            cwd = repo / cwd
        log_path = raw_dir / f"{check_id.lower()}-log.txt"
        try:
            proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=int(spec.get("timeout_sec", 900)), check=False)
            log_path.write_text(f"命令：{json.dumps(argv, ensure_ascii=False)}\n退出码：{proc.returncode}\n\n[标准输出]\n{proc.stdout}\n[错误输出]\n{proc.stderr}", encoding="utf-8")
            status = "passed" if proc.returncode == 0 else "failed"
            message = "自动检查命令成功" if proc.returncode == 0 else f"自动检查命令退出码为 {proc.returncode}"
        except subprocess.TimeoutExpired as exc:
            log_path.write_text(f"命令超时：{exc}", encoding="utf-8")
            status, message = "error", "自动检查命令超时"
        except OSError as exc:
            log_path.write_text(f"命令启动失败：{exc}", encoding="utf-8")
            status, message = "error", f"自动检查命令无法启动：{exc}"
        proof = evidence(log_path, output, f"{title}原始日志")
        checks.append(check(check_id, title, status, message, required=required, proofs=[proof]))
        commands.append({"id": check_id, "argv": argv, "status": status, "evidence": proof})
    return checks, commands


def run_codeql(
    config: dict[str, Any],
    repo: Path,
    raw_dir: Path,
    output: Path,
    changed_files: set[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """创建本次仓库的 CodeQL 数据库，执行安全查询并以 SARIF 严重级别形成门禁。"""
    check_id = "CODEQL"
    title = "CodeQL 深度数据流安全扫描"
    required = bool(config.get("required", True))
    executable = config.get("executable", "codeql")
    language = str(config.get("language") or "").strip()
    query = str(config.get("query") or "").strip()
    blocking_levels = {str(value).lower() for value in config.get("blocking_levels", ["error"])}
    security_threshold_value = config.get("blocking_security_severity", 7.0)
    sarif_path = output / "codeql-results.sarif"
    summary_path = output / "codeql-findings.json"
    log_path = raw_dir / "codeql-log.txt"
    log_lines: list[str] = []

    def finish(
        status: str,
        message: str,
        findings: list[dict[str, Any]] | None = None,
        errors: list[str] | None = None,
        scanned_language: str | None = None,
        total_sarif_findings: int | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        payload = {
            "status": status,
            "language": scanned_language or language,
            "query": query,
            "blocking_levels": sorted(blocking_levels),
            "blocking_security_severity": security_threshold_value,
            "changed_file_count": None if changed_files is None else len(changed_files),
            "total_sarif_findings": total_sarif_findings if total_sarif_findings is not None else len(findings or []),
            "findings": findings or [],
            "errors": errors or [],
        }
        write_json(summary_path, payload)
        log_path.write_text("\n".join(log_lines + [message]) + "\n", encoding="utf-8")
        proofs = [evidence(summary_path, output, "CodeQL SARIF 发现摘要") , evidence(log_path, output, "CodeQL 数据库与分析日志")]
        if sarif_path.is_file():
            proofs.append(evidence(sarif_path, output, "CodeQL SARIF 原始结果"))
        return check(check_id, title, status, message, required=required, proofs=proofs), {"id": check_id, "status": status, "language": scanned_language or language, "query": query, "findings": len(findings or []), "evidence": [proofs[0]]}

    if not isinstance(executable, str) or not executable.strip() or not language or not query:
        return finish("error", "CodeQL executable、language 和 query 必须配置为非空值", errors=["CodeQL 配置不完整"])
    invalid_levels = blocking_levels - {"error", "warning", "note", "none"}
    if invalid_levels:
        return finish("error", "CodeQL blocking_levels 无效：" + ", ".join(sorted(invalid_levels)), errors=["SARIF 严重级别配置无效"])
    try:
        security_threshold = float(security_threshold_value) if security_threshold_value is not None else None
    except (TypeError, ValueError):
        return finish("error", "CodeQL blocking_security_severity 必须是 0 到 10 的数字或 null", errors=["security-severity 阈值无效"])
    if security_threshold is not None and not 0 <= security_threshold <= 10:
        return finish("error", "CodeQL blocking_security_severity 必须介于 0 和 10 之间", errors=["security-severity 阈值超界"])
    source_root_value = str(config.get("source_root") or "{repo_root}")
    source_root = Path(source_root_value.replace("{repo_root}", str(repo)))
    if not source_root.is_absolute():
        source_root = repo / source_root
    if not source_root.is_dir():
        return finish("error", f"CodeQL source_root 不存在：{source_root}", errors=["源码根目录不存在"])

    timeout_sec = int(config.get("timeout_sec", 3600))
    db_root = Path(tempfile.mkdtemp(prefix="cql-"))
    build_output = db_root / "build-output"
    build_output.mkdir()
    database_path = db_root / "database"
    try:
        create_argv = [executable, "database", "create", f"--language={language}", f"--source-root={source_root}"]
        build_command = config.get("build_command")
        if build_command:
            if not isinstance(build_command, str):
                return finish("error", "CodeQL build_command 必须是命令字符串；不配置时由 CodeQL 自动构建", errors=["build_command 类型无效"])
            build_command = build_command.strip()
            if not build_command:
                return finish("error", "CodeQL build_command 不能为空字符串", errors=["build_command 配置无效"])
            build_command = (build_command
                .replace("{repo_root}", str(repo))
                .replace("{source_root}", str(source_root))
                .replace("{codeql_temp}", str(build_output)))
            create_argv.append(f"--command={build_command}")
        if config.get("threads") is not None:
            create_argv.append(f"--threads={int(config['threads'])}")
        if config.get("ram_mb") is not None:
            create_argv.append(f"--ram={int(config['ram_mb'])}")
        create_argv.append(str(database_path))
        log_lines.append("数据库创建命令：" + json.dumps(create_argv, ensure_ascii=False))
        child_env = os.environ.copy()
        try:
            created = subprocess.run(create_argv, cwd=source_root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_sec, check=False, env=child_env)
        except subprocess.TimeoutExpired:
            return finish("error", f"CodeQL 数据库创建超时（{timeout_sec} 秒）", errors=["database create 超时"])
        except OSError as exc:
            return finish("error", f"CodeQL 无法启动：{exc}", errors=[str(exc)])
        log_lines.extend(["database create 退出码：" + str(created.returncode), created.stdout, created.stderr])
        if created.returncode != 0:
            return finish("error", f"CodeQL 数据库创建失败，退出码 {created.returncode}", errors=["database create 失败"])

        analyze_argv = [executable, "database", "analyze", f"--format={config.get('format', 'sarif-latest')}", "--no-sarif-add-snippets", "--no-sarif-add-file-contents", f"--output={sarif_path}"]
        if config.get("threads") is not None:
            analyze_argv.append(f"--threads={int(config['threads'])}")
        if config.get("ram_mb") is not None:
            analyze_argv.append(f"--ram={int(config['ram_mb'])}")
        analyze_argv.extend([str(database_path), query])
        log_lines.append("安全分析命令：" + json.dumps(analyze_argv, ensure_ascii=False))
        try:
            analyzed = subprocess.run(analyze_argv, cwd=source_root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_sec, check=False, env=child_env)
        except subprocess.TimeoutExpired:
            return finish("error", f"CodeQL 安全分析超时（{timeout_sec} 秒）", errors=["database analyze 超时"])
        except OSError as exc:
            return finish("error", f"CodeQL 安全分析无法启动：{exc}", errors=[str(exc)])
        log_lines.extend(["database analyze 退出码：" + str(analyzed.returncode), analyzed.stdout, analyzed.stderr])
        if analyzed.returncode != 0:
            return finish("error", f"CodeQL 安全分析失败，退出码 {analyzed.returncode}", errors=["database analyze 失败"])
        if not sarif_path.is_file():
            return finish("error", "CodeQL 成功退出但没有生成 SARIF 文件", errors=["SARIF 结果缺失"])
        try:
            sarif = json.loads(sarif_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return finish("error", f"CodeQL SARIF 无法解析：{exc}", errors=["SARIF 无效"])
        if not isinstance(sarif, dict) or not isinstance(sarif.get("runs"), list) or not sarif["runs"]:
            return finish("error", "CodeQL SARIF 缺少有效 runs 数据", errors=["SARIF 结构无效"])
        findings: list[dict[str, Any]] = []
        sarif_errors: list[str] = []
        for run in sarif["runs"]:
            if not isinstance(run, dict):
                continue
            tool = run.get("tool") if isinstance(run.get("tool"), dict) else {}
            driver = tool.get("driver") if isinstance(tool.get("driver"), dict) else {}
            rule_definitions = list(driver.get("rules", []))
            for extension in tool.get("extensions", []):
                if isinstance(extension, dict):
                    rule_definitions.extend(extension.get("rules", []))
            rules_by_id = {str(rule.get("id")): rule for rule in rule_definitions if isinstance(rule, dict) and rule.get("id")}
            for invocation in run.get("invocations", []):
                if isinstance(invocation, dict) and not invocation.get("executionSuccessful", True):
                    sarif_errors.append("CodeQL SARIF 标记分析执行不成功")
            for result in run.get("results", []):
                if not isinstance(result, dict):
                    continue
                rule_id = str(result.get("ruleId") or "unknown")
                rule = rules_by_id.get(rule_id, {})
                rule_properties = rule.get("properties") if isinstance(rule.get("properties"), dict) else {}
                problem_severity = str(rule_properties.get("problem.severity") or "").lower()
                level = problem_severity if problem_severity in {"error", "warning", "note", "none"} else str(result.get("level") or "warning").lower()
                try:
                    security_severity = float(rule_properties["security-severity"]) if rule_properties.get("security-severity") is not None else None
                except (TypeError, ValueError):
                    security_severity = None
                location = {}
                locations = result.get("locations", [])
                if locations and isinstance(locations[0], dict):
                    physical = locations[0].get("physicalLocation", {})
                    artifact = physical.get("artifactLocation", {}) if isinstance(physical, dict) else {}
                    region = physical.get("region", {}) if isinstance(physical, dict) else {}
                    location = {"path": artifact.get("uri"), "line": region.get("startLine")}
                message = result.get("message", {})
                touch_paths = sorted(sarif_result_paths(result))
                findings.append({
                    "rule_id": rule_id,
                    "level": level,
                    "security_severity": security_severity,
                    "message": str(message.get("text") or "") if isinstance(message, dict) else "",
                    "paths": touch_paths,
                    **location,
                })
        total_sarif_findings = len(findings)
        if changed_files is not None:
            findings = [
                item
                for item in findings
                if normalize_sarif_path(item.get("path")) in changed_files
                or any(path in changed_files for path in item.get("paths", []))
            ]
        if sarif_errors:
            return finish("error", "CodeQL SARIF 报告分析执行异常", findings, sarif_errors, total_sarif_findings=total_sarif_findings)
        blocking = [item for item in findings if item["level"] in blocking_levels or (security_threshold is not None and item["security_severity"] is not None and item["security_severity"] >= security_threshold)]
        if blocking:
            return finish("failed", f"CodeQL 深度分析在本次变更文件中发现 {len(blocking)} 项阻断问题（范围内 {len(findings)} 项，SARIF 全量 {total_sarif_findings} 项）", findings, total_sarif_findings=total_sarif_findings)
        return finish("passed", f"CodeQL 深度分析完成：本次变更文件 {len(findings)} 项，SARIF 全量 {total_sarif_findings} 项；范围内未命中阻断级别", findings, total_sarif_findings=total_sarif_findings)
    finally:
        shutil.rmtree(db_root, ignore_errors=True)


def execute(args: argparse.Namespace) -> int:
    repo = Path(args.repo_root).resolve()
    config_path = Path(args.config).resolve()
    output = Path(args.output_dir).resolve()
    raw_dir = output / "raw"
    output.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)
    if not repo.is_dir():
        raise ValueError(f"仓库目录不存在：{repo}")
    git(repo, "rev-parse", "--show-toplevel")
    config_bytes = config_path.read_bytes()
    config = json.loads(config_bytes.decode("utf-8"))
    snapshot_path = output / "config-snapshot.json"
    snapshot_path.write_bytes(config_bytes)
    started = iso_now()

    if args.mode == "pull-request" and not args.head_ref:
        raise ValueError("pull-request 模式必须提供 --head-ref")
    commit = git(repo, "rev-parse", args.head_ref or "HEAD")
    if args.mode == "pull-request" and git(repo, "rev-parse", "HEAD") != commit:
        raise ValueError("PR 模式要求本地 HEAD 与 --head-ref 一致")
    author = args.author.strip()
    reviewer = args.reviewer.strip()
    approver = args.approver.strip()
    if not author or not reviewer or not approver:
        raise ValueError("author、reviewer、approver 均不能为空")
    base = args.base_ref
    files = list_changed_files(repo, base, args.head_ref, args.mode)
    before = worktree_fingerprint(repo, base)
    git_context = {
        "repository": str(repo), "mode": args.mode, "base_ref": base,
        "head_ref": args.head_ref, "commit": commit, "author": author,
        "reviewer": reviewer, "approver": approver, "changed_files": files,
        "worktree_fingerprint_before": before, "captured_at": started,
    }
    git_path = output / "git-context.json"
    write_json(git_path, git_context)
    git_proof = evidence(git_path, output, "提交、差异和评审身份上下文")

    scope_cfg = config.get("scope", {})
    allow = list(scope_cfg.get("allowed_paths", []))
    deny = list(scope_cfg.get("forbidden_paths", []))
    scope_errors = []
    if not files and bool(scope_cfg.get("require_changes", True)):
        scope_errors.append("差异为空")
    for name in files:
        if match(name, deny):
            scope_errors.append(f"命中禁止路径：{name}")
        if allow and not match(name, allow):
            scope_errors.append(f"不在允许范围：{name}")
    checks = [check("CHANGE_SCOPE", "变更范围", "failed" if scope_errors else "passed", "；".join(scope_errors) if scope_errors else f"范围检查通过，共 {len(files)} 个文件", proofs=[git_proof])]

    independent = reviewer != author
    checks.append(check("REVIEW_INDEPENDENCE", "评审独立性", "passed" if independent else "failed", "评审人不同于实现作者" if independent else "评审人不能是实现作者", proofs=[git_proof]))
    if approver == author:
        checks.append(check("APPROVER_INDEPENDENCE", "审批独立性", "failed", "实现作者不能作为准入审批人", proofs=[git_proof]))
    else:
        checks.append(check("APPROVER_INDEPENDENCE", "审批独立性", "passed", "审批人不是实现作者", proofs=[git_proof]))

    checklist_path = Path(args.checklist).resolve()
    decision_path = Path(args.decision).resolve()
    checklist_payload = json.loads(checklist_path.read_text(encoding="utf-8"))
    decision_payload = json.loads(decision_path.read_text(encoding="utf-8"))
    review_errors, checklist_items, findings = validate_checklist(
        checklist_payload,
        expected_reviewer=reviewer,
        author=author,
        required_ids=[str(item) for item in config.get("review", {}).get("required_check_ids", [])],
        allow_na=bool(config.get("review", {}).get("allow_not_applicable", False)),
    )
    checklist_copy = output / "review-checklist.json"
    write_json(checklist_copy, checklist_payload)
    checklist_proof = evidence(checklist_copy, output, "独立评审检查单")
    checks.append(check("REVIEW_CHECKLIST", "评审检查单完整性", "failed" if review_errors else "passed", "；".join(review_errors) if review_errors else "评审检查项及依据完整", proofs=[checklist_proof]))
    for item in checklist_items:
        checks.append(check(f"REVIEW_{item['id']}", f"人工评审：{item['id']}", item["status"], item["message"], proofs=[checklist_proof]))

    automated, commands = run_automated_checks(config, repo, base, args.head_ref, raw_dir, output)
    checks.extend(automated)
    codeql_cfg = config.get("codeql", {})
    if codeql_cfg.get("enabled", False):
        codeql_check, codeql_command = run_codeql(codeql_cfg, repo, raw_dir, output, changed_files=set(files))
        checks.append(codeql_check)
        commands.append(codeql_command)
    decision_errors, requested, decision_payload = validate_decision(decision_payload, reviewer=reviewer, author=author, approver=approver)
    decision_copy = output / "admission-decision.json"
    write_json(decision_copy, decision_payload)
    decision_proof = evidence(decision_copy, output, "人工合并准入裁定")
    checks.append(check("ADMISSION_DECISION", "合并准入裁定", "failed" if decision_errors else "passed", "；".join(decision_errors) if decision_errors else f"裁定结构有效：{requested}", proofs=[decision_proof]))

    after = worktree_fingerprint(repo, base)
    stable_path = output / "worktree-integrity.json"
    write_json(stable_path, {"before": before, "after": after, "stable": before == after, "checked_at": iso_now()})
    checks.append(check("WORKTREE_INTEGRITY", "评审期间工作树完整性", "passed" if before == after else "failed", "评审期间工作树未变化" if before == after else "评审期间工作树发生变化", proofs=[evidence(stable_path, output, "执行前后工作树指纹")]))

    required_not_passed = [item["id"] for item in checks if item["required"] and item["status"] != "passed"]
    blocking_findings = [item for item in findings if item["severity"] in {"critical", "high"} and item["disposition"] not in CLOSED]
    if requested == "block" or required_not_passed or blocking_findings:
        outcome = "block"
    elif requested == "conditional":
        outcome = "conditional_pass"
    else:
        outcome = "pass"

    findings_path = output / "findings.json"
    write_json(findings_path, {"commit": commit, "findings": findings, "count": len(findings)})
    check_evidence = [proof for item in checks for proof in item.get("evidence", [])]
    result = {
        "schema_version": "1.0",
        "run_id": args.run_id,
        "change_id": args.change_id,
        "scope": "standalone-independent-review-and-admission",
        "mode": args.mode,
        "commit": commit,
        "base_ref": base,
        "head_ref": args.head_ref,
        "author": author,
        "reviewer": reviewer,
        "approver": approver,
        "config_sha256": digest(snapshot_path),
        "started_at": started,
        "finished_at": iso_now(),
        "outcome": outcome,
        "requested_decision": requested,
        "blocking_checks_not_passed": required_not_passed,
        "blocking_findings": [item["id"] for item in blocking_findings],
        "checks": checks,
        "findings_file": evidence(findings_path, output, "评审发现清单"),
        "summary": {
            "total": len(checks),
            "passed": sum(item["status"] == "passed" for item in checks),
            "failed": sum(item["status"] == "failed" for item in checks),
            "error": sum(item["status"] == "error" for item in checks),
            "not_run": sum(item["status"] == "not_run" for item in checks),
            "findings": len(findings),
        },
        "commands": commands,
        "evidence": check_evidence,
    }
    result_path = output / "result.json"
    write_json(result_path, result)
    render_report(result, checklist_payload, decision_payload, findings, output)
    print(f"[{outcome}] 独立评审准入结果：{result_path}")
    return 0 if outcome in {"pass", "conditional_pass"} else 1


def render_report(result: dict[str, Any], checklist: dict[str, Any], decision: dict[str, Any], findings: list[dict[str, Any]], output: Path) -> None:
    lines = [
        "# 独立评审与合并准入报告", "",
        f"- 变更：`{result['change_id']}`", f"- 提交：`{result['commit']}`",
        f"- 作者：{result['author']}", f"- 独立评审人：{result['reviewer']}",
        f"- 审批人：{result['approver']}", f"- 裁定：`{decision.get('decision')}`",
        f"- 最终门禁：**{result['outcome']}**", "",
        "## 检查结果", "", "| 检查项 | 结果 | 必需 | 说明 |", "|---|---|---:|---|",
    ]
    lines.extend(f"| {item['id']} {item['title']} | {item['status']} | {'是' if item['required'] else '否'} | {item['message']} |" for item in result["checks"])
    lines.extend(["", "## 发现", "", "| 编号 | 严重级别 | 处置 | 责任人 | 期限 | 描述 |", "|---|---|---|---|---|---|"])
    if findings:
        lines.extend(f"| {item['id']} | {item['severity']} | {item['disposition']} | {item.get('owner') or '—'} | {item.get('due_at') or '—'} | {item['description']} |" for item in findings)
    else:
        lines.append("| — | — | — | — | — | 无登记发现 |")
    lines.extend(["", "## 裁定理由", "", str(decision.get("rationale") or "—"), "", "## 条件与残余风险", ""])
    lines.extend([f"- 条件：{item}" for item in decision.get("conditions", [])] or ["- 无"])
    lines.extend([f"- 残余风险：{item}" for item in decision.get("residual_risks", [])] or ["- 无"])
    (output / "review-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def cli() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="执行不依赖上游流程的通用独立评审与合并准入")
    parser.add_argument("--config", required=True, help="项目适配配置 JSON")
    parser.add_argument("--repo-root", required=True, help="目标 Git 仓库")
    parser.add_argument("--base-ref", required=True, help="差异基准提交/分支")
    parser.add_argument("--head-ref", help="PR 模式目标提交")
    parser.add_argument("--mode", choices=["local-diff", "pull-request"], default="local-diff")
    parser.add_argument("--author", required=True, help="本次实现作者")
    parser.add_argument("--reviewer", required=True, help="独立评审人")
    parser.add_argument("--approver", required=True, help="合并准入审批人")
    parser.add_argument("--checklist", required=True, help="填写完成的评审检查单 JSON")
    parser.add_argument("--decision", required=True, help="填写完成的准入裁定 JSON")
    parser.add_argument("--change-id", default="CHANGE-LOCAL")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--output-dir", required=True, help="本次评审产物目录")
    return parser


if __name__ == "__main__":
    try:
        options = cli().parse_args()
        if not options.run_id:
            options.run_id = now().strftime("%Y%m%d-%H%M%S")
        raise SystemExit(execute(options))
    except Exception as exc:
        print(f"[运行错误] {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2)
