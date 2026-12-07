#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段4独立评审运行器：本地CodeQL、人工检查单和G3裁定。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from adapters.f2_pr_selfcheck.common import command_env, now_iso, read_json, read_yaml
    from adapters.gate_exceptions import load_stage_gate, upstream_gate_state
    from adapters.f3_independent_review.static_security_adapter import run_static_security_check
    from adapters.f3_independent_review.review_writer import (
        make_review_check,
        validate_prior_evidence,
        validate_review_checklist,
        validate_review_decision,
        write_stage4_result,
    )
else:
    from adapters.f2_pr_selfcheck.common import command_env, now_iso, read_json, read_yaml
    from adapters.gate_exceptions import load_stage_gate, upstream_gate_state
    from .static_security_adapter import run_static_security_check
    from .review_writer import (
        make_review_check,
        validate_prior_evidence,
        validate_review_checklist,
        validate_review_decision,
        write_stage4_result,
    )


def _load_inputs(args: argparse.Namespace) -> tuple[Path, dict[str, Any], Path, dict[str, Any], Path, dict[str, Any]]:
    """读取运行清单、F3门禁和阶段4配置档。"""
    run_dir = Path(args.run_dir).resolve()
    manifest_path = run_dir / "run-manifest.json"
    if not manifest_path.exists():
        raise ValueError(f"运行清单不存在：{manifest_path}")
    manifest = read_json(manifest_path)
    stage = next((item for item in manifest.get("stages", []) if item.get("flow_id") == "F3"), None)
    if not stage:
        raise ValueError("运行清单缺少F3阶段")
    gate_path = run_dir / str(stage.get("config_path") or "")
    if not gate_path.exists():
        raise ValueError(f"F3门禁配置不存在：{gate_path}")
    gate = read_yaml(gate_path)
    if gate.get("version") != 2:
        raise ValueError("F3门禁配置版本必须为2")

    profile_path = Path(args.profile).resolve() if args.profile else run_dir / "config-snapshot" / "stage4-profile.yaml"
    if not profile_path.exists():
        raise ValueError(f"阶段4配置档不存在：{profile_path}")
    profile = read_yaml(profile_path)
    if profile.get("module") != manifest.get("module"):
        raise ValueError("阶段4配置档模块与运行清单不一致")
    return run_dir, manifest, gate_path, gate, profile_path, profile


def _check_upstream(run_dir: Path, manifest: dict[str, Any]) -> tuple[bool, str]:
    """检查G2是否已放行：pass 或未过期的 conditional_pass 均可继续。"""
    stage = next((item for item in manifest.get("stages", []) if item.get("flow_id") == "F2"), None)
    if not stage:
        return False, "运行清单缺少F2"
    path = run_dir / str(stage.get("result_path") or "")
    if not path.exists():
        return False, "F2结果不存在"
    result = read_json(path)
    state = upstream_gate_state(
        result,
        gate=load_stage_gate(run_dir, stage),
        label="G2",
    )
    return state["ok"], state["message"]


def _manual_check(
    check_id: str,
    validation: dict[str, Any],
    *,
    fallback_message: str,
) -> dict[str, Any]:
    """根据检查单中的单项状态构造评审检查。"""
    item = (validation.get("check_map") or {}).get(check_id)
    if not isinstance(item, dict):
        return make_review_check(check_id, "failed", fallback_message, validation.get("evidence", []), source="manual")
    return make_review_check(
        check_id,
        str(item.get("status") or "failed"),
        str(item.get("message") or fallback_message),
        validation.get("evidence", []),
        source="manual",
    )


def run_stage4(args: argparse.Namespace) -> int:
    """执行F3并写出独立评审结果。"""
    try:
        run_dir, manifest, gate_path, gate, profile_path, profile = _load_inputs(args)
    except Exception as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2

    reviewer = str(args.reviewer or (manifest.get("owners") or {}).get("reviewer") or "").strip()
    author = str((manifest.get("owners") or {}).get("author") or "").strip()
    independent = bool(reviewer and author and reviewer != author)
    if args.validate_only:
        print("[阶段4配置检查通过]")
        print(f"  运行目录：{run_dir}")
        print(f"  门禁配置：{gate_path}")
        print(f"  阶段4配置：{profile_path}")
        print(f"  检查项：{len(gate.get('checks', []))}")
        print(f"  评审人独立：{independent}")
        return 0 if independent else 1

    upstream_ok, upstream_message = _check_upstream(run_dir, manifest)
    if not upstream_ok:
        print(f"[错误] {upstream_message}", file=sys.stderr)
        return 1
    if not independent:
        print("[错误] 评审人必须独立于实现作者，且不能为空", file=sys.stderr)
        return 1

    stage = next(item for item in manifest.get("stages", []) if item.get("flow_id") == "F3")
    stage_dir = (run_dir / str(stage.get("result_path") or "")).parent
    result_path = stage_dir / "result.json"
    if result_path.exists():
        current = read_json(result_path)
        if current.get("outcome") not in {"pending", "not_run"}:
            print(f"[错误] 阶段4结果已经完成，不能覆盖：{result_path}", file=sys.stderr)
            return 1

    started_at = now_iso()
    attempt_name = "attempt-" + started_at.replace(":", "").replace("+", "-")
    raw_dir = stage_dir / "raw" / attempt_name
    raw_dir.mkdir(parents=True, exist_ok=False)
    repo_root = Path(args.repo_root or profile.get("repository", {}).get("path") or "").resolve()
    if not repo_root.exists():
        print(f"[错误] 仓库路径不存在：{repo_root}", file=sys.stderr)
        return 1
    env = command_env(profile)

    required_ids = list(((profile.get("review_checklist") or {}).get("required_ids") or []))
    checklist = validate_review_checklist(
        review_file=Path(args.review_checklist_file).resolve() if args.review_checklist_file else None,
        required_ids=required_ids,
        reviewer=reviewer,
        author=author,
        allow_not_applicable=bool((profile.get("review_checklist") or {}).get("allow_not_applicable", False)),
        stage_dir=stage_dir,
        run_dir=run_dir,
    )
    prior = validate_prior_evidence(run_dir=run_dir, manifest=manifest)
    codeql = run_static_security_check(
        profile=profile,
        manifest=manifest,
        repo_root=repo_root,
        raw_dir=raw_dir,
        run_dir=run_dir,
        env=env,
        preview=bool(args.codeql_preview),
    )
    decision = validate_review_decision(
        decision_file=Path(args.review_decision_file).resolve() if args.review_decision_file else None,
        reviewer=reviewer,
        stage_dir=stage_dir,
        run_dir=run_dir,
    )

    checks: list[dict[str, Any]] = [
        make_review_check(
            "REV-001",
            "passed" if independent and ((checklist.get("check_map") or {}).get("REV-001", {}).get("status") == "passed") else "failed",
            "评审人独立于实现作者" if independent else "评审人与实现作者隔离不足",
            checklist.get("evidence", []),
            source="manual",
        ),
        make_review_check("REV-002", str(prior["status"]), str(prior["message"]), prior.get("evidence", []), source="hybrid"),
        _manual_check("REV-003", checklist, fallback_message="缺少方案、契约和架构边界评审"),
        _manual_check("REV-004", checklist, fallback_message="缺少权限、安全、Secret和数据保护评审"),
        _manual_check("REV-005", checklist, fallback_message="缺少测试有效性评审"),
        _manual_check("REV-006", checklist, fallback_message="缺少AI和自动探索疑点复核"),
        make_review_check("REV-007", str(prior["status"]), str(prior["message"]), prior.get("evidence", []), source="automated"),
        _manual_check("REV-008", checklist, fallback_message="缺少未关闭发现管理评审"),
        make_review_check("REV-009", str(codeql["status"]), str(codeql["message"]), codeql.get("evidence", []), source="automated"),
        make_review_check("REV-010", str(checklist["status"]), str(checklist["message"]), checklist.get("evidence", []), source="hybrid"),
        make_review_check("REV-011", str(decision["status"]), str(decision["message"]), decision.get("evidence", []), source="manual"),
    ]
    findings = list(checklist.get("findings", [])) + list(codeql.get("findings", []))
    notes = {
        "startedAt": started_at,
        "author": author,
        "reviewer": reviewer,
        "independent": independent,
        "repoRoot": str(repo_root),
        "baseCommit": manifest.get("base_commit"),
        "headCommit": manifest.get("commit"),
        "profilePath": str(profile_path),
        "gatePath": str(gate_path),
        "codeqlPreview": bool(args.codeql_preview),
        "requirementIds": prior.get("requirement_ids", []),
        "upstreamOutcomes": prior.get("upstream_outcomes", {}),
        "inheritedBlockers": prior.get("blockers", []),
    }
    try:
        result = write_stage4_result(
            run_dir=run_dir,
            stage_dir=stage_dir,
            manifest=manifest,
            gate=gate,
            checks=checks,
            findings=findings,
            codeql=codeql,
            checklist=checklist,
            decision=decision,
            notes=notes,
            inherited_blockers=prior.get("blockers", []),
        )
    except Exception as exc:
        print(f"[错误] 阶段4结果写入失败：{exc}", file=sys.stderr)
        return 2

    print(f"[阶段4完成] 结论：{result.get('outcome')}")
    print(f"  运行目录：{run_dir}")
    print(f"  检查：{result.get('summary', {}).get('passed', 0)} passed / {result.get('summary', {}).get('total', 0)}")
    print(f"  结果：{stage_dir / 'result.md'}")
    return 0 if result.get("outcome") in {"pass", "conditional_pass"} else 1


def build_parser() -> argparse.ArgumentParser:
    """构建阶段4命令行参数。"""
    parser = argparse.ArgumentParser(description="qualityflow 阶段4独立评审与本地CodeQL")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--profile")
    parser.add_argument("--repo-root")
    parser.add_argument("--reviewer")
    parser.add_argument("--review-checklist-file")
    parser.add_argument("--review-decision-file")
    parser.add_argument("--codeql-preview", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    return parser


def main() -> int:
    """命令行入口。"""
    parser = build_parser()
    args = parser.parse_args()
    try:
        return run_stage4(args)
    except Exception as exc:
        print(f"[未处理错误] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
