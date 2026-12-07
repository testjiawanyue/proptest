#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段3 PR提交前自审运行器。"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from adapters.f2_pr_selfcheck.architecture_adapter import run_architecture_check
    from adapters.f2_pr_selfcheck.command_adapter import run_profile_command
    from adapters.f2_pr_selfcheck.common import (
        command_env,
        evidence,
        find_executable,
        now_iso,
        read_json,
        read_yaml,
        sha256_file,
        write_json,
    )
    from adapters.f2_pr_selfcheck.external_review_adapter import import_external_review
    from adapters.f2_pr_selfcheck.pr_metadata_adapter import load_pr_metadata
    from adapters.f2_pr_selfcheck.git_adapter import capture_repository, worktree_fingerprint
    from adapters.f2_pr_selfcheck.lint_adapter import evaluate_lint
    from adapters.f2_pr_selfcheck.result_writer import make_check, write_stage3_result
    from adapters.f2_pr_selfcheck.scope_adapter import check_scope
    from adapters.f2_pr_selfcheck.secret_adapter import scan_secrets
    from adapters.f2_pr_selfcheck.self_review_adapter import validate_self_review
    from adapters.f2_pr_selfcheck.semgrep_adapter import run_semgrep
    from adapters.gate_exceptions import load_stage_gate, upstream_gate_state
else:
    from .architecture_adapter import run_architecture_check
    from .command_adapter import run_profile_command
    from .common import command_env, evidence, find_executable, now_iso, read_json, read_yaml, sha256_file, write_json
    from .external_review_adapter import import_external_review
    from .pr_metadata_adapter import load_pr_metadata
    from .git_adapter import capture_repository, worktree_fingerprint
    from .lint_adapter import evaluate_lint
    from .result_writer import make_check, write_stage3_result
    from .scope_adapter import check_scope
    from .secret_adapter import scan_secrets
    from .self_review_adapter import validate_self_review
    from .semgrep_adapter import run_semgrep
    from adapters.gate_exceptions import load_stage_gate, upstream_gate_state


def _command_error_hint(result: Any) -> str:
    """从命令输出里摘出最能说明失败原因的一行。

    优先取 ``error`` 关键字所在行及其下一行（构建工具常把真正原因写在下一行，
    例如 ``error during build:`` 后面紧跟 ``[safe-delete]...``），找不到再退回
    ``failed`` 关键字。只用于消息可读性，不参与判定。
    """
    text = "\n".join([str(getattr(result, "stdout", "") or ""), str(getattr(result, "stderr", "") or "")])
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for keyword in ("error", "failed"):
        for index, line in enumerate(lines):
            if keyword not in line.lower():
                continue
            detail = line
            if index + 1 < len(lines):
                detail = f"{line} / {lines[index + 1]}"
            return detail[:220]
    return ""


def _load_inputs(args: argparse.Namespace) -> tuple[Path, dict[str, Any], Path, dict[str, Any], Path, dict[str, Any]]:
    """读取运行清单、门禁配置和阶段3配置档。"""
    run_dir = Path(args.run_dir).resolve()
    manifest_path = run_dir / "run-manifest.json"
    if not manifest_path.exists():
        raise ValueError(f"运行清单不存在：{manifest_path}")
    manifest = read_json(manifest_path)

    stage = next((item for item in manifest.get("stages", []) if item.get("flow_id") == "F2"), None)
    if not stage:
        raise ValueError("运行清单缺少F2阶段")
    gate_path = run_dir / str(stage.get("config_path") or "")
    if not gate_path.exists():
        raise ValueError(f"F2门禁配置不存在：{gate_path}")
    gate = read_yaml(gate_path)
    if gate.get("version") != 2:
        raise ValueError("当前运行不是阶段3 v2配置；请使用新运行和G2 v2配置")

    profile_path = Path(args.profile).resolve() if args.profile else run_dir / "config-snapshot" / "stage3-profile.yaml"
    if not profile_path.exists():
        raise ValueError(f"阶段3配置档不存在：{profile_path}")
    profile = read_yaml(profile_path)
    if profile.get("module") != manifest.get("module"):
        raise ValueError("阶段3配置档模块与运行清单不一致")

    stage_dir = run_dir / "stages" / "f2-implementation-selfcheck"
    if not stage_dir.exists():
        stage_dir = (run_dir / str(stage.get("result_path") or "")).parent
    return run_dir, manifest, gate_path, gate, profile_path, profile


def _check_upstream(run_dir: Path, manifest: dict[str, Any]) -> tuple[bool, str]:
    """检查F1是否已放行；pass 或未过期的 conditional_pass 均可进入阶段3。"""
    stages = manifest.get("stages", [])
    f1 = next((item for item in stages if item.get("flow_id") == "F1"), None)
    if not f1:
        return False, "运行清单缺少F1"
    path = run_dir / str(f1.get("result_path") or "")
    if not path.exists():
        return False, "F1结果不存在"
    result = read_json(path)
    state = upstream_gate_state(result, gate=load_stage_gate(run_dir, f1), label="G1")
    return state["ok"], state["message"]


def _command_evidence(result: Any, run_dir: Path, description: str) -> list[dict[str, Any]]:
    """把命令日志转为证据对象。"""
    if not result.log_path:
        return []
    path = Path(result.log_path).resolve()
    return [
        {
            "type": "command-log",
            "path": str(path.relative_to(run_dir)).replace("\\", "/"),
            "sha256": sha256_file(path),
            "redacted": False,
            "description": description,
        }
    ]


def _tool_versions(profile: dict[str, Any], context: dict[str, str], raw_dir: Path, env: dict[str, str]) -> dict[str, Any]:
    """采集工具版本；不因单个工具缺失中止其它检查。"""
    toolchain = profile.get("toolchain", {}) or {}
    specs = [
        ("java", str(toolchain.get("java_home") or "") + "\\bin\\java.exe" if toolchain.get("java_home") else "java", ["-version"]),
        ("maven", str(toolchain.get("maven") or "mvn"), ["-v"]),
        ("node", str(toolchain.get("node") or "node"), ["--version"]),
        ("npm", str(toolchain.get("npm") or "npm"), ["--version"]),
        ("git", "git", ["--version"]),
        ("semgrep", str(toolchain.get("semgrep") or "semgrep"), ["--version"]),
    ]
    results: dict[str, Any] = {}
    for name, executable, args in specs:
        resolved = find_executable(executable)
        if not resolved:
            results[name] = {"available": False, "version": None, "error": f"未找到：{executable}"}
            continue
        try:
            proc = subprocess.run(
                [resolved, *args],
                cwd=context["repo_root"],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            results[name] = {
                "available": True,
                "path": resolved,
                "exitCode": proc.returncode,
                "version": output.splitlines()[0] if output else "",
                "output": output,
            }
        except Exception as exc:
            results[name] = {"available": True, "path": resolved, "error": f"{type(exc).__name__}: {exc}"}
    payload = {"capturedAt": now_iso(), "tools": results}
    write_json(raw_dir / "tool-versions.json", payload)
    return payload


def _write_failure_input(raw_dir: Path, failed_ids: list[str]) -> Path:
    """写入失败分类输入，作为SELF-006证据。"""
    path = raw_dir / "failure-classification-input.json"
    write_json(path, {"failedChecks": failed_ids, "generatedAt": now_iso()})
    return path


def run_stage3(args: argparse.Namespace) -> int:
    """执行阶段3检查并写入结果。"""
    try:
        run_dir, manifest, gate_path, gate, profile_path, profile = _load_inputs(args)
    except Exception as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2

    if args.validate_only:
        print("[阶段3配置检查通过]")
        print(f"  运行目录：{run_dir}")
        print(f"  门禁配置：{gate_path}")
        print(f"  阶段3配置：{profile_path}")
        print(f"  检查项：{len(gate.get('checks', []))}")
        return 0

    upstream_ok, upstream_message = _check_upstream(run_dir, manifest)
    if not upstream_ok:
        print(f"[错误] {upstream_message}", file=sys.stderr)
        return 1

    args.mode = args.mode or str(profile.get("mode_default") or "local-diff")
    stage = next(item for item in manifest.get("stages", []) if item.get("flow_id") == "F2")
    stage_dir = (run_dir / str(stage.get("result_path") or "")).parent
    result_path = stage_dir / "result.json"
    if result_path.exists():
        current = read_json(result_path)
        if current.get("outcome") not in {"pending", "not_run"}:
            print(f"[错误] 阶段3结果已经完成，不能覆盖：{result_path}", file=sys.stderr)
            return 1

    started_at = now_iso()
    attempt_name = "attempt-" + started_at.replace(":", "").replace("+", "-")
    raw_dir = stage_dir / "raw" / attempt_name
    raw_dir.mkdir(parents=True, exist_ok=False)

    repo_root = Path(args.repo_root or profile.get("repository", {}).get("path") or "").resolve()
    if not repo_root.exists():
        print(f"[错误] 仓库路径不存在：{repo_root}", file=sys.stderr)
        return 1
    context = {
        "repo_root": str(repo_root),
        "run_dir": str(run_dir),
        "stage_dir": str(stage_dir),
        "raw_dir": str(raw_dir),
        "python": sys.executable,
    }
    # 把 toolchain 里的工具路径注入占位符上下文，供 {maven}/{npm}/{npx} 等使用。
    toolchain = profile.get("toolchain", {}) or {}
    for key in ("java_home", "maven", "node", "npm", "npx", "semgrep"):
        value = str(toolchain.get(key) or "").strip()
        if value:
            context[key] = value
    env = command_env(profile)
    _tool_versions(profile, context, raw_dir, env)

    pr_metadata, pr_reason = load_pr_metadata(
        pr_file=Path(args.pr_metadata_file).resolve() if args.pr_metadata_file else None,
        pr_url=args.pr_url,
        base_sha=args.base_commit or manifest.get("base_commit") or manifest.get("commit"),
        head_sha=args.head_commit,
    )
    if pr_metadata:
        base_commit = str(pr_metadata.get("base_sha") or args.base_commit or manifest.get("base_commit") or manifest.get("commit"))
        head_commit = str(pr_metadata.get("head_sha") or args.head_commit or "") or None
    else:
        base_commit = str(args.base_commit or manifest.get("base_commit") or manifest.get("commit"))
        head_commit = args.head_commit

    try:
        before = capture_repository(
            repo=repo_root,
            base_commit=base_commit,
            head_commit=head_commit,
            raw_dir=raw_dir,
            run_dir=run_dir,
            mode=args.mode,
            pr_metadata=pr_metadata,
        )
    except Exception as exc:
        print(f"[错误] Git证据采集失败：{exc}", file=sys.stderr)
        return 1

    scope = check_scope(
        profile=profile,
        changed_files=before.get("changedFiles", []),
        pr_metadata=pr_metadata,
        mode=args.mode,
        raw_dir=raw_dir,
        run_dir=run_dir,
        remote_urls=list((before.get("remoteUrls") or {}).values()),
    )

    command_results: list[Any] = []
    backend = run_profile_command(
        check_id="SELF-002",
        profile=profile,
        command_key="backend_build",
        context=context,
        raw_dir=raw_dir,
        env=env,
    )
    command_results.append(backend)
    frontend_typecheck = run_profile_command(
        check_id="SELF-003",
        profile=profile,
        command_key="frontend_typecheck",
        context=context,
        raw_dir=raw_dir,
        env=env,
    )
    command_results.append(frontend_typecheck)
    frontend_build = run_profile_command(
        check_id="SELF-003",
        profile=profile,
        command_key="frontend_build",
        context=context,
        raw_dir=raw_dir,
        env=env,
    )
    command_results.append(frontend_build)
    frontend_lint = run_profile_command(
        check_id="SELF-004",
        profile=profile,
        command_key="frontend_lint",
        context=context,
        raw_dir=raw_dir,
        env=env,
    )
    command_results.append(frontend_lint)

    lint_profile = profile.get("lint", {}) or {}
    baseline_value = lint_profile.get("baseline_file")
    baseline_path = Path(str(baseline_value)).resolve() if baseline_value else None
    lint = evaluate_lint(result=frontend_lint, baseline_file=baseline_path, raw_dir=raw_dir, run_dir=run_dir)

    semgrep = run_semgrep(
        profile=profile,
        repo_root=repo_root,
        raw_dir=raw_dir,
        run_dir=run_dir,
        changed_files=before.get("changedFiles", []),
        env=env,
        scan_full=bool(args.scan_full_semgrep),
    )
    secret = scan_secrets(
        profile=profile,
        repo_root=repo_root,
        raw_dir=raw_dir,
        run_dir=run_dir,
        changed_files=before.get("changedFiles", []),
    )
    architecture = run_architecture_check(
        profile=profile,
        repo_root=repo_root,
        changed_files=before.get("changedFiles", []),
        raw_dir=raw_dir,
        run_dir=run_dir,
    )
    self_review = validate_self_review(
        review_file=Path(args.self_review_file).resolve() if args.self_review_file else None,
        required_ids=list(profile.get("self_review", {}).get("required_checklist_ids", []) or []),
        allow_not_applicable=bool(profile.get("self_review", {}).get("allow_not_applicable", True)),
        stage_dir=stage_dir,
        run_dir=run_dir,
    )

    external_review_config = dict(profile.get("external_review", {}) or {})
    external_review_config.setdefault(
        "requirement_id_pattern",
        str(profile.get("repository", {}).get("requirement_id_pattern") or r"FEAT-\d+"),
    )
    external_review_config["worktree_fingerprint"] = before.get("worktreeFingerprint", {}).get("fingerprint")
    external_review = import_external_review(
        pr_metadata=pr_metadata,
        review_file=Path(args.external_review_file).resolve() if args.external_review_file else None,
        provider=args.external_review_provider,
        config=external_review_config,
        repo_root=repo_root,
        raw_dir=raw_dir,
        run_dir=run_dir,
        env=env,
    )

    after_fingerprint = worktree_fingerprint(repo_root, base_commit)
    after_path = raw_dir / "worktree-after.json"
    write_json(after_path, {"capturedAt": now_iso(), **after_fingerprint})
    fingerprint_changed = (
        before.get("worktreeFingerprint", {}).get("fingerprint")
        != after_fingerprint.get("fingerprint")
    )

    all_findings: list[dict[str, Any]] = []
    for item in scope.get("findings", []) + semgrep.get("findings", []) + secret.get("findings", []) + architecture.get("findings", []):
        all_findings.append(item)
    for comment in external_review.get("findings", []):
        all_findings.append(comment)
    for item in (self_review.get("payload") or {}).get("findings", []):
        if isinstance(item, dict):
            all_findings.append({"source": "self-review", **item})

    frontend_failed_parts: list[str] = []
    if not frontend_typecheck.passed:
        frontend_failed_parts.append("类型检查")
    if not frontend_build.passed:
        frontend_failed_parts.append("生产构建")
    frontend_status = "passed" if not frontend_failed_parts else "failed"
    frontend_message = "前端类型检查和生产构建通过"
    if frontend_failed_parts:
        # 只说"失败"无法区分代码缺陷与环境阻断（例如沙箱安全删除拦截 dist 清理），
        # 把日志里的首个错误行带上，避免把环境问题读成代码问题。
        frontend_message = f"前端{'、'.join(frontend_failed_parts)}失败"
        detail = _command_error_hint(frontend_build if not frontend_build.passed else frontend_typecheck)
        if detail:
            frontend_message = f"{frontend_message}：{detail}"
    fingerprint_evidence = evidence(after_path, evidence_type="worktree-fingerprint", description="执行后工作树指纹", root=run_dir)

    git_scope_evidence = evidence(raw_dir / "git-scope.json", evidence_type="git-scope", description="PR提交、差异和工作树指纹", root=run_dir)
    review_diff_evidence = evidence(raw_dir / "review-diff.patch", evidence_type="review-diff", description="PR差异补丁", root=run_dir)

    preliminary_checks = [
        make_check(
            "SELF-001",
            str(scope["status"]),
            str(scope["message"]),
            scope.get("evidence", []) + [git_scope_evidence, review_diff_evidence],
            source="hybrid",
        ),
        make_check(
            "SELF-002",
            "passed" if backend.passed else "failed",
            "后端编译和打包通过" if backend.passed else (backend.error or f"后端构建失败，退出码 {backend.exit_code}"),
            _command_evidence(backend, run_dir, "后端构建日志"),
        ),
        make_check(
            "SELF-003",
            frontend_status,
            frontend_message,
            _command_evidence(frontend_typecheck, run_dir, "前端类型检查日志") + _command_evidence(frontend_build, run_dir, "前端生产构建日志"),
        ),
        make_check("SELF-004", str(lint["status"]), str(lint["message"]), lint.get("evidence", [])),
        make_check("SELF-005", str(self_review["status"]), str(self_review["message"]), self_review.get("evidence", []), source="manual"),
        make_check(
            "SELF-007",
            "failed" if fingerprint_changed else "passed",
            "执行前后工作树指纹一致" if not fingerprint_changed else "执行前后工作树指纹发生变化",
            [git_scope_evidence, fingerprint_evidence],
        ),
        make_check("SEC-001", str(secret["status"]), str(secret["message"]), secret.get("evidence", [])),
        make_check("SEC-002", str(semgrep["status"]), str(semgrep["message"]), semgrep.get("evidence", [])),
        make_check("AI-001", str(external_review["status"]), str(external_review["message"]), external_review.get("evidence", []), source="ai"),
        make_check("ARCH-001", str(architecture["status"]), str(architecture["message"]), architecture.get("evidence", [])),
    ]

    failed_ids = [item["id"] for item in preliminary_checks if item["status"] != "passed"]
    failure_input = _write_failure_input(raw_dir, failed_ids)
    preliminary_checks.append(
        make_check(
            "SELF-006",
            "passed",
            f"已完成 {len(failed_ids)} 项未通过检查的分类输入",
            [evidence(failure_input, evidence_type="failure-classification-input", description="阶段3失败分类输入", root=run_dir)],
        )
    )

    notes = {
        "startedAt": started_at,
        "mode": args.mode,
        "repoRoot": str(repo_root),
        "baseCommit": base_commit,
        "headCommit": before.get("headCommit"),
        "profilePath": str(profile_path),
        "gatePath": str(gate_path),
        "theoreticalTests": "not_run_in_stage3",
        "unitTestsDeferredTo": "F4",
        "prReason": pr_reason,
        "requirementIds": scope.get("requirement_ids", []),
        "changedFileCount": before.get("changedFileCount", 0),
        "semgrepScanFull": bool(args.scan_full_semgrep),
        "externalReviewProvider": external_review.get("payload", {}).get("provider"),
        "externalReviewMode": external_review.get("payload", {}).get("mode"),
        "externalReviewStatus": external_review.get("status"),
        "fingerprintChanged": fingerprint_changed,
    }

    try:
        result = write_stage3_result(
            run_dir=run_dir,
            stage_dir=stage_dir,
            manifest=manifest,
            gate=gate,
            check_results=preliminary_checks,
            all_findings=all_findings,
            command_results=[item.to_dict() for item in command_results],
            pr_review_payload=external_review.get("payload"),
            run_notes=notes,
        )
    except Exception as exc:
        print(f"[错误] 阶段3结果写入失败：{exc}", file=sys.stderr)
        return 2

    print(f"[阶段3完成] 结论：{result.get('outcome')}")
    print(f"  运行目录：{run_dir}")
    print(f"  检查：{result.get('summary', {}).get('passed', 0)} passed / {result.get('summary', {}).get('total', 0)}")
    print(f"  结果：{stage_dir / 'result.md'}")
    return 0 if result.get("outcome") in {"pass", "conditional_pass"} else 1


def build_parser() -> argparse.ArgumentParser:
    """构建阶段3命令行参数。"""
    parser = argparse.ArgumentParser(description="qualityflow 阶段3 PR提交前自审")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--mode", choices=["local-diff", "pull-request"], default=None)
    parser.add_argument("--repo-root")
    parser.add_argument("--base-commit")
    parser.add_argument("--head-commit")
    parser.add_argument("--profile")
    parser.add_argument("--pr-url")
    parser.add_argument("--pr-metadata-file")
    parser.add_argument("--external-review-file")
    parser.add_argument("--external-review-provider")
    parser.add_argument("--self-review-file")
    parser.add_argument("--scan-full-semgrep", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    return parser


def main() -> int:
    """命令行入口。"""
    parser = build_parser()
    args = parser.parse_args()
    try:
        return run_stage3(args)
    except Exception as exc:
        print(f"[未处理错误] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())