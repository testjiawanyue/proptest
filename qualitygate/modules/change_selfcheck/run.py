#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用变更自检门禁：不依赖 qualityflow 或任何上游阶段。"""
from __future__ import annotations

import argparse
import fnmatch
from functools import reduce
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def git(repo: Path, *args: str) -> str:
    # 保持中文、日文等非 ASCII 路径为 UTF-8 原文，避免 Git 八进制转义影响路径匹配和证据可读性。
    proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode:
        raise RuntimeError(f"git {' '.join(args)} 失败：{proc.stderr.strip()}")
    return proc.stdout.strip()


def changed_files(repo: Path, base: str, head: str | None, mode: str) -> list[str]:
    if mode == "pull-request":
        names = git(repo, "diff", "--name-only", f"{base}...{head}").splitlines()
    else:
        names = git(repo, "diff", "--name-only", base).splitlines()
        names += git(repo, "ls-files", "--others", "--exclude-standard").splitlines()
    return sorted({name.replace("\\", "/").strip() for name in names if name.strip()})


def fingerprint(repo: Path, base: str) -> str:
    digest = hashlib.sha256()
    diff = subprocess.run(["git", "-c", "core.quotePath=false", "diff", "--binary", base], cwd=repo, capture_output=True, check=False)
    if diff.returncode:
        raise RuntimeError("无法计算工作树差异指纹")
    digest.update(b"DIFF\0" + diff.stdout + b"\0UNTRACKED\0")
    for rel in git(repo, "ls-files", "--others", "--exclude-standard").splitlines():
        path = repo / rel
        if path.is_file() and not any(part in {".git", "node_modules", "dist", "target"} for part in path.parts):
            digest.update(rel.replace("\\", "/").encode("utf-8"))
            digest.update(bytes.fromhex(sha256(path)))
    return digest.hexdigest()


def matches(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern.replace("\\", "/")) for pattern in patterns)


def evidence(path: Path, output: Path, description: str) -> dict[str, str]:
    return {"path": path.relative_to(output).as_posix(), "sha256": sha256(path), "description": description}


def check_result(check_id: str, title: str, status: str, required: bool, message: str, evidences: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {
        "id": check_id,
        "title": title,
        "status": status,
        "required": required,
        "severity": "blocking" if required else "advisory",
        "message": message,
        "executed_at": now(),
        "evidence": evidences or [],
    }


def run_command(spec: dict[str, Any], repo: Path, base: str, head: str | None, raw: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    check_id = str(spec.get("id") or "CMD-UNKNOWN")
    title = str(spec.get("title") or check_id)
    required = bool(spec.get("required", True))
    command = spec.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
        return check_result(check_id, title, "error", required, "command 必须是非空字符串数组；不会通过 shell 执行"), {"id": check_id, "status": "error"}
    replacements = {"{repo_root}": str(repo), "{base_ref}": base, "{head_ref}": head or ""}
    argv = [reduce(lambda current, pair: current.replace(pair[0], pair[1]), replacements.items(), value) for value in command]
    cwd_value = str(spec.get("cwd") or ".")
    cwd = Path(cwd_value.replace("{repo_root}", str(repo)))
    if not cwd.is_absolute():
        cwd = repo / cwd
    log_path = raw / f"{check_id.lower()}-command.log"
    try:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=int(spec.get("timeout_sec", 900)), check=False)
        log_path.write_text(f"命令：{json.dumps(argv, ensure_ascii=False)}\n退出码：{proc.returncode}\n\n[stdout]\n{proc.stdout}\n[stderr]\n{proc.stderr}", encoding="utf-8")
        status = "passed" if proc.returncode == 0 else "failed"
        message = "命令执行成功" if proc.returncode == 0 else f"命令退出码为 {proc.returncode}"
    except subprocess.TimeoutExpired as exc:
        log_path.write_text(f"命令超时：{json.dumps(argv, ensure_ascii=False)}\n{exc}", encoding="utf-8")
        status, message = "error", "命令执行超时"
    except OSError as exc:
        log_path.write_text(f"命令启动失败：{exc}", encoding="utf-8")
        status, message = "error", f"命令无法启动：{exc}"
    ev = {"path": log_path.relative_to(raw.parent).as_posix(), "sha256": sha256(log_path), "description": f"{title}执行日志"}
    return check_result(check_id, title, status, required, message, [ev]), {"id": check_id, "argv": argv, "status": status, "log": ev["path"]}


def run_semgrep(spec: dict[str, Any], repo: Path, files: list[str], raw: Path, output: Path) -> dict[str, Any]:
    """只扫描本次变更文件，并归档不含源码片段的结构化发现。"""
    check_id = "SEMGREP"
    title = "Semgrep 静态分析"
    required = bool(spec.get("required", True))
    scan_path = output / "semgrep-scan.json"
    log_path = raw / "semgrep-command.log"
    blocking_severities = {str(value).upper() for value in spec.get("blocking_severities", ["ERROR"])}
    invalid_severities = blocking_severities - {"ERROR", "WARNING", "INFO", "INVENTORY"}
    if invalid_severities:
        message = "Semgrep blocking_severities 无效：" + ", ".join(sorted(invalid_severities))
        write_json(scan_path, {"status": "error", "findings": [], "errors": [message]})
        log_path.write_text(message + "\n", encoding="utf-8")
        return check_result(check_id, title, "error", required, message, [evidence(scan_path, output, "Semgrep 结构化结果"), evidence(log_path, output, "Semgrep 运行日志")])

    executable = spec.get("executable", "semgrep")
    semgrep_config = spec.get("config", "auto")
    if isinstance(executable, str) and executable.strip():
        executable_prefix = [executable]
    elif isinstance(executable, list) and executable and all(isinstance(arg, str) and arg for arg in executable):
        executable_prefix = executable
    else:
        executable_prefix = []
    if not executable_prefix or not isinstance(semgrep_config, str) or not semgrep_config.strip():
        message = "Semgrep executable 必须是非空字符串或字符串参数数组，config 必须是非空字符串"
        write_json(scan_path, {"status": "error", "findings": [], "errors": [message]})
        log_path.write_text(message + "\n", encoding="utf-8")
        return check_result(check_id, title, "error", required, message, [evidence(scan_path, output, "Semgrep 结构化结果"), evidence(log_path, output, "Semgrep 运行日志")])

    targets = [repo / rel for rel in files if (repo / rel).is_file()]
    if not targets:
        payload = {"status": "passed", "scanned_files": 0, "blocking_severities": sorted(blocking_severities), "findings": [], "errors": []}
        write_json(scan_path, payload)
        log_path.write_text("没有仍存在的变更文件可供 Semgrep 扫描。\n", encoding="utf-8")
        return check_result(check_id, title, "passed", required, "没有仍存在的变更文件可供 Semgrep 扫描", [evidence(scan_path, output, "Semgrep 结构化结果"), evidence(log_path, output, "Semgrep 运行日志")])

    argv = [*executable_prefix, "scan", "--json", "--quiet", "--metrics=off", "--config", semgrep_config, *[str(path) for path in targets]]
    timeout_sec = int(spec.get("timeout_sec", 600))
    try:
        child_env = os.environ.copy()
        child_env.pop("PYTHONHOME", None)
        child_env.pop("PYTHONPATH", None)
        child_env["PYTHONUTF8"] = "1"
        executable_path = Path(executable_prefix[0])
        if os.name == "nt" and executable_path.is_absolute():
            child_env["PATH"] = str(executable_path.parent) + os.pathsep + child_env.get("PATH", "")
        proc = subprocess.run(argv, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_sec, check=False, env=child_env)
        try:
            semgrep_result = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            message = f"Semgrep 未返回有效 JSON（退出码 {proc.returncode}）：{exc}"
            write_json(scan_path, {"status": "error", "scanned_files": len(targets), "findings": [], "errors": [message]})
            log_path.write_text(f"命令：{json.dumps(argv, ensure_ascii=False)}\n退出码：{proc.returncode}\n{message}\n[错误输出]\n{proc.stderr}", encoding="utf-8")
            return check_result(check_id, title, "error", required, message, [evidence(scan_path, output, "Semgrep 结构化结果"), evidence(log_path, output, "Semgrep 运行日志")])

        results = semgrep_result.get("results", [])
        errors = semgrep_result.get("errors", [])
        if not isinstance(results, list) or not isinstance(errors, list):
            errors = ["Semgrep JSON 中 results/errors 字段格式无效"]
            results = []
        findings = []
        for item in results:
            if not isinstance(item, dict):
                continue
            extra = item.get("extra") if isinstance(item.get("extra"), dict) else {}
            start = item.get("start") if isinstance(item.get("start"), dict) else {}
            findings.append({
                "check_id": str(item.get("check_id") or ""),
                "path": str(item.get("path") or ""),
                "line": start.get("line"),
                "severity": str(extra.get("severity") or "INFO").upper(),
                "message": str(extra.get("message") or ""),
            })
        blocking = [item for item in findings if item["severity"] in blocking_severities]
        execution_errors = [str(item.get("message") or item) if isinstance(item, dict) else str(item) for item in errors]
        if proc.returncode not in {0, 1} and not execution_errors:
            execution_errors.append(f"Semgrep 退出码为 {proc.returncode}")
        status = "error" if execution_errors else ("failed" if blocking else "passed")
        if execution_errors:
            message = f"Semgrep 执行异常：{'; '.join(execution_errors)}"
        elif blocking:
            message = f"扫描 {len(targets)} 个变更文件，发现 {len(blocking)} 项阻断问题（共 {len(findings)} 项）"
        else:
            message = f"扫描 {len(targets)} 个变更文件，未发现达到阻断级别的问题（共 {len(findings)} 项）"
        payload = {
            "status": status,
            "scanned_files": len(targets),
            "blocking_severities": sorted(blocking_severities),
            "findings": findings,
            "blocking_findings": len(blocking),
            "errors": execution_errors,
        }
        write_json(scan_path, payload)
        log_path.write_text(f"命令：{json.dumps(argv, ensure_ascii=False)}\n退出码：{proc.returncode}\n结果：{message}\n[错误输出]\n{proc.stderr}", encoding="utf-8")
        return check_result(check_id, title, status, required, message, [evidence(scan_path, output, "Semgrep 结构化结果（不含源码片段）"), evidence(log_path, output, "Semgrep 运行日志")])
    except subprocess.TimeoutExpired as exc:
        message = f"Semgrep 扫描超时（{timeout_sec} 秒）"
        write_json(scan_path, {"status": "error", "scanned_files": len(targets), "findings": [], "errors": [message]})
        log_path.write_text(f"命令：{json.dumps(argv, ensure_ascii=False)}\n{message}\n{exc}", encoding="utf-8")
        return check_result(check_id, title, "error", required, message, [evidence(scan_path, output, "Semgrep 结构化结果"), evidence(log_path, output, "Semgrep 运行日志")])
    except OSError as exc:
        message = f"Semgrep 无法启动：{exc}"
        write_json(scan_path, {"status": "error", "scanned_files": len(targets), "findings": [], "errors": [message]})
        log_path.write_text(f"命令：{json.dumps(argv, ensure_ascii=False)}\n{message}", encoding="utf-8")
        return check_result(check_id, title, "error", required, message, [evidence(scan_path, output, "Semgrep 结构化结果"), evidence(log_path, output, "Semgrep 运行日志")])


def run(args: argparse.Namespace) -> int:
    config_path = Path(args.config).resolve()
    repo = Path(args.repo_root).resolve()
    output = Path(args.output_dir).resolve()
    raw = output / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    config_bytes = config_path.read_bytes()
    config = json.loads(config_bytes.decode("utf-8"))
    config_snapshot = output / "config-snapshot.json"
    config_snapshot.write_bytes(config_bytes)
    config_hash = sha256(config_snapshot)
    if not repo.is_dir():
        raise ValueError(f"仓库目录不存在：{repo}")
    (repo / ".git").exists() or git(repo, "rev-parse", "--show-toplevel")

    started = now()
    base = args.base_ref
    head = args.head_ref
    if args.mode == "pull-request" and not head:
        raise ValueError("pull-request 模式必须提供 --head-ref")
    commit = git(repo, "rev-parse", head or "HEAD")
    if args.mode == "pull-request" and git(repo, "rev-parse", "HEAD") != commit:
        raise ValueError("PR 模式要求本地检出 HEAD 与 --head-ref 一致，避免用错工作树执行检查")
    before_fingerprint = fingerprint(repo, base)
    files = changed_files(repo, base, head, args.mode)
    git_payload = {"repo_root": str(repo), "mode": args.mode, "base_ref": base, "head_ref": head, "commit": commit, "changed_files": files, "fingerprint_before": before_fingerprint, "captured_at": started}
    git_path = output / "git-context.json"
    write_json(git_path, git_payload)
    git_ev = [evidence(git_path, output, "提交、差异文件和执行前工作树指纹")]

    scope = config.get("scope", {})
    allowed = scope.get("allowed_paths", [])
    forbidden = scope.get("forbidden_paths", [])
    scope_errors = []
    if not files and not scope.get("allow_empty_diff", False):
        scope_errors.append("变更差异为空")
    for name in files:
        if matches(name, forbidden):
            scope_errors.append(f"命中禁止路径：{name}")
        if allowed and not matches(name, allowed):
            scope_errors.append(f"不在允许路径内：{name}")
    checks = [check_result("SCOPE", "变更范围检查", "failed" if scope_errors else "passed", True, "；".join(scope_errors) if scope_errors else f"范围检查通过，共 {len(files)} 个变更文件", git_ev)]

    text_exts = set(config.get("secret_scan", {}).get("extensions", [".java", ".js", ".mjs", ".ts", ".vue", ".json", ".yaml", ".yml", ".properties", ".xml", ".sql", ".md", ".txt"]))
    secret_rules = config.get("secret_scan", {}).get("patterns", [])
    compiled = [(str(item.get("id", "secret-pattern")), re.compile(str(item["regex"]))) for item in secret_rules]
    secret_findings = []
    scanned = 0
    for rel in files:
        path = repo / rel
        if not path.is_file() or path.suffix.lower() not in text_exts or path.stat().st_size > int(config.get("secret_scan", {}).get("max_file_bytes", 2_097_152)):
            continue
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        scanned += 1
        for line_no, line in enumerate(content.splitlines(), 1):
            if "${" in line or "{{" in line:
                continue
            for rule_id, pattern in compiled:
                if pattern.search(line):
                    secret_findings.append({"rule_id": rule_id, "file": rel, "line": line_no, "message": "疑似敏感信息，具体内容不记录"})
    secret_path = output / "secret-scan.json"
    secret_status = "error" if not compiled else ("failed" if secret_findings else "passed")
    secret_message = "未配置有效扫描规则，不能判定为通过" if not compiled else f"扫描 {scanned} 个变更文件，命中 {len(secret_findings)} 项"
    write_json(secret_path, {"scanned_files": scanned, "findings": secret_findings, "configured_rules": len(compiled), "completed_at": now()})
    checks.append(check_result("SECRET", "敏感信息扫描", secret_status, True, secret_message, [evidence(secret_path, output, "脱敏敏感信息扫描结果")]))

    semgrep = config.get("semgrep", {})
    if semgrep.get("enabled", False):
        checks.append(run_semgrep(semgrep, repo, files, raw, output))

    for spec in config.get("commands", []):
        item, _ = run_command(spec, repo, base, head, raw)
        checks.append(item)

    architecture = config.get("architecture", {})
    forbidden_text = [(str(item.get("id", "architecture")), re.compile(str(item["regex"]))) for item in architecture.get("forbidden_patterns", [])]
    arch_findings = []
    for rel in files:
        path = repo / rel
        if not path.is_file() or path.stat().st_size > int(architecture.get("max_file_bytes", 2_097_152)):
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line_no, line in enumerate(lines, 1):
            for rule_id, pattern in forbidden_text:
                if pattern.search(line):
                    arch_findings.append({"rule_id": rule_id, "file": rel, "line": line_no, "message": "命中配置的架构禁用模式"})
    arch_path = output / "architecture-findings.json"
    write_json(arch_path, {"findings": arch_findings, "completed_at": now()})
    if architecture.get("enabled", False):
        checks.append(check_result("ARCH", "架构边界检查", "failed" if arch_findings else "passed", bool(architecture.get("required", True)), f"命中 {len(arch_findings)} 项架构规则" if arch_findings else "未命中架构禁用规则", [evidence(arch_path, output, "架构规则检查结果")]))

    review_path = Path(args.review_file).resolve() if args.review_file else None
    review_cfg = config.get("self_review", {})
    required_review = bool(review_cfg.get("required", True))
    review_ev: list[dict[str, str]] = []
    review_error = ""
    if review_path and review_path.is_file():
        try:
            review = json.loads(review_path.read_text(encoding="utf-8"))
            items = {str(x.get("id")): x for x in review.get("checklist", []) if isinstance(x, dict)}
            for item_id in review_cfg.get("required_ids", []):
                item = items.get(str(item_id))
                if not item or item.get("result") not in {"passed", "not_applicable"} or (item.get("result") == "not_applicable" and not review_cfg.get("allow_not_applicable", False)):
                    review_error = f"自审项缺失或未通过：{item_id}"
                    break
            open_findings = [x for x in review.get("findings", []) if isinstance(x, dict) and x.get("status", "open") not in {"resolved", "false-positive", "accepted-risk"}]
            if open_findings:
                review_error = f"存在 {len(open_findings)} 条未关闭的自审发现"
            if not review.get("reviewer"):
                review_error = "自审 reviewer 不能为空"
            copied = output / "self-review.json"
            write_json(copied, review)
            review_ev = [evidence(copied, output, "人工自审记录副本")]
        except (OSError, json.JSONDecodeError, AttributeError, TypeError) as exc:
            review_error = f"自审文件无效：{exc}"
    else:
        review_error = "未提供自审文件"
        template_path = output / "self-review.template.json"
        write_json(template_path, {"reviewer": "", "reviewed_at": "", "checklist": [{"id": x, "result": "failed", "note": "请填写"} for x in review_cfg.get("required_ids", [])], "findings": []})
        review_ev = [evidence(template_path, output, "待填写人工自审模板")]
    checks.append(check_result("SELF_REVIEW", "人工自审", "failed" if review_error else "passed", required_review, review_error or "自审记录完整", review_ev))

    external_review = Path(args.external_review_file).resolve() if args.external_review_file else None
    if external_review:
        try:
            payload = json.loads(external_review.read_text(encoding="utf-8"))
            imported = output / "external-review.json"
            write_json(imported, payload)
            checks.append(check_result("EXTERNAL_REVIEW", "外部评审导入", "passed", False, "外部评审结果已导入；仅作辅助信息", [evidence(imported, output, "外部评审结果副本")]))
        except (OSError, json.JSONDecodeError) as exc:
            checks.append(check_result("EXTERNAL_REVIEW", "外部评审导入", "error", False, f"外部评审文件无法读取：{exc}"))

    after_fingerprint = fingerprint(repo, base)
    fingerprint_path = output / "worktree-fingerprint.json"
    write_json(fingerprint_path, {"before": before_fingerprint, "after": after_fingerprint, "same": before_fingerprint == after_fingerprint, "captured_at": now()})
    checks.append(check_result("WORKTREE_STABLE", "执行期间工作树稳定性", "passed" if before_fingerprint == after_fingerprint else "failed", True, "执行前后工作树指纹一致" if before_fingerprint == after_fingerprint else "执行期间工作树发生变化", [evidence(fingerprint_path, output, "执行前后工作树指纹")]))

    required_not_passed = [x["id"] for x in checks if x["required"] and x["status"] != "passed"]
    outcome = "pass" if not required_not_passed else "block"
    result = {
        "schema_version": "1.0",
        "module": str(config.get("module") or "unspecified"),
        "change_id": args.change_id,
        "scope": "standalone-change-selfcheck",
        "mode": args.mode,
        "commit": commit,
        "config_sha256": config_hash,
        "base_ref": base,
        "head_ref": head,
        "started_at": started,
        "finished_at": now(),
        "outcome": outcome,
        "checks": checks,
        "summary": {"total": len(checks), "passed": sum(x["status"] == "passed" for x in checks), "failed": sum(x["status"] == "failed" for x in checks), "error": sum(x["status"] == "error" for x in checks), "not_run": sum(x["status"] == "not_run" for x in checks)},
        "blocking_checks_not_passed": required_not_passed,
    }
    result_path = output / "result.json"
    write_json(result_path, result)
    rows = ["# 通用变更自检结果", "", f"- 模块：{result['module']}", f"- 变更：{args.change_id}", f"- 提交：{commit}", f"- 结论：**{outcome}**", "", "| 检查项 | 状态 | 必需 | 说明 |", "|---|---|---:|---|"]
    rows += [f"| {x['id']} {x['title']} | {x['status']} | {'是' if x['required'] else '否'} | {x['message']} |" for x in checks]
    (output / "result.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"[{outcome}] 结果：{result_path}")
    return 0 if outcome == "pass" else 1


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description="按模块配置执行独立的提交前变更自检，不要求前后阶段结果")
    cli.add_argument("--config", required=True, help="通用能力配置 JSON")
    cli.add_argument("--repo-root", required=True, help="目标代码仓库根目录")
    cli.add_argument("--base-ref", required=True, help="差异基准提交、分支或标签")
    cli.add_argument("--head-ref", help="PR 模式目标提交")
    cli.add_argument("--mode", choices=["local-diff", "pull-request"], default="local-diff")
    cli.add_argument("--change-id", default="LOCAL-CHANGE")
    cli.add_argument("--output-dir", required=True, help="本次运行证据输出目录")
    cli.add_argument("--review-file", help="人工自审 JSON")
    cli.add_argument("--external-review-file", help="可选外部评审 JSON，仅作辅助信息")
    return cli


if __name__ == "__main__":
    try:
        raise SystemExit(run(parser().parse_args()))
    except Exception as exc:
        print(f"[运行错误] {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2)
