# -*- coding: utf-8 -*-
"""F4 运行前置检查。

任何缺失前置都必须失败关闭。没有账号、只读数据库、当前环境快照或 G3 通过结论时，
F4 不能生成 pass。
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from adapters.f2_pr_selfcheck.common import read_json, read_yaml, sha256_file
from adapters.gate_exceptions import load_stage_gate, upstream_gate_state
from .environment_adapter import validate_account_matrix, validate_environment_snapshot
from .f4_common import resolve_configured_path, worst_status


def _stage(manifest: dict[str, Any], flow_id: str) -> dict[str, Any] | None:
    """从 manifest 查找阶段。"""
    return next((item for item in manifest.get("stages", []) if item.get("flow_id") == flow_id), None)


def _result_for_stage(run_dir: Path, manifest: dict[str, Any], flow_id: str) -> tuple[dict[str, Any] | None, str | None]:
    """读取阶段结果。"""
    stage = _stage(manifest, flow_id)
    if not stage:
        return None, f"运行清单缺少 {flow_id}"
    path = run_dir / str(stage.get("result_path") or "")
    if not path.exists():
        return None, f"{flow_id} 结果不存在：{path}"
    try:
        return read_json(path), None
    except Exception as exc:
        return None, f"{flow_id} 结果无法读取：{exc}"


def _git_value(repo_root: Path, *args: str) -> str | None:
    """执行只读 Git 查询。"""
    try:
        completed = subprocess.run(
            ["git", "-C", str(repo_root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except Exception:
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip()


def _f1_artifacts(run_dir: Path, manifest: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    """确认 F1 测试计划和契约仍在当前运行中。"""
    stage = _stage(manifest, "F1")
    if not stage:
        return {"status": "not_run", "message": "运行清单缺少 F1，不能从计划直接跳到 F4"}
    result_path = run_dir / str(stage.get("result_path") or "")
    stage_dir = result_path.parent
    if not result_path.exists():
        return {"status": "unconfirmed", "message": f"F1 结果不存在：{result_path}"}
    try:
        result = read_json(result_path)
    except Exception as exc:
        return {"status": "error", "message": f"F1 结果无法读取：{exc}"}
    if result.get("outcome") not in {"pass", "conditional_pass"}:
        return {
            "status": "unconfirmed",
            "message": f"F1 当前结论为 {result.get('outcome')}，不能直接进入 F4",
        }
    f1_state = upstream_gate_state(result, gate=load_stage_gate(run_dir, stage), label="G1")
    if not f1_state["ok"]:
        return {"status": "unconfirmed", "message": f1_state["message"]}
    if result.get("commit") != manifest.get("commit"):
        return {"status": "unconfirmed", "message": "F1 结果未绑定当前提交"}
    if result.get("environment_fingerprint") != (manifest.get("environment") or {}).get("fingerprint"):
        return {"status": "unconfirmed", "message": "F1 结果未绑定当前环境指纹"}
    required = [str(item) for item in (profile.get("preflight", {}) or {}).get("required_f1_artifacts", []) or []]
    missing = [item for item in required if not (stage_dir / item).exists()]
    if missing:
        return {"status": "unconfirmed", "message": f"F1 必需产物缺失：{', '.join(missing)}"}
    return {"status": "passed", "message": "F1 测试计划、数据计划和权限契约产物存在"}


def _template_integrity(profile: dict[str, Any], profile_path: Path) -> dict[str, Any]:
    """校验模板基线已审批且当前文件摘要一致。"""
    config = (profile.get("preflight", {}) or {}).get("template_integrity", {}) or {}
    if config.get("required") is not True:
        return {"status": "skipped", "message": "当前配置未要求模板完整性基线"}
    baseline_path = resolve_configured_path(str(config.get("baseline_file") or ""), profile_path.parent)
    if baseline_path is not None and not baseline_path.exists():
        snapshot_candidate = profile_path.parent / "f4" / baseline_path.name
        if snapshot_candidate.exists():
            baseline_path = snapshot_candidate
    if baseline_path is None or not baseline_path.exists():
        return {"status": "unconfirmed", "message": "模板完整性基线不存在"}
    try:
        baseline = read_json(baseline_path)
    except Exception as exc:
        return {"status": "error", "message": f"模板完整性基线无法读取：{exc}"}
    if baseline.get("status") != "approved":
        return {"status": "unconfirmed", "message": f"模板完整性基线尚未审批：{baseline.get('status')}"}
    if not baseline.get("reviewed_by") or not baseline.get("reviewed_at"):
        return {"status": "unconfirmed", "message": "模板完整性基线缺少审批人和审批时间"}
    mismatches: list[str] = []
    missing: list[str] = []
    for item in baseline.get("templates", []) or []:
        path = resolve_configured_path(str(item.get("path") or ""), baseline_path.parent)
        if path is None or not path.exists():
            missing.append(str(item.get("path")))
            continue
        if sha256_file(path) != item.get("sha256"):
            mismatches.append(str(item.get("path")))
    if missing:
        return {"status": "failed", "message": f"模板文件缺失：{', '.join(missing)}"}
    if mismatches:
        return {"status": "failed", "message": f"模板摘要与已审批基线不一致：{', '.join(mismatches)}"}
    return {"status": "passed", "message": "模板版本、摘要和审批基线一致"}


def run_preflight(
    *,
    run_dir: Path,
    manifest: dict[str, Any],
    profile: dict[str, Any],
    profile_path: Path,
    environment_document: dict[str, Any] | None,
    account_document: dict[str, Any] | None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """执行 F4 前置检查并返回可审计明细。"""
    checks: list[dict[str, Any]] = []

    g3_result, g3_error = _result_for_stage(run_dir, manifest, "F3")
    g3_state = upstream_gate_state(
        g3_result,
        gate=load_stage_gate(run_dir, _stage(manifest, "F3")),
        label="G3",
    )
    upstream_conditional = False
    blockers: list[str] = []
    # 结论与证据分开记录：结论未放行只封顶 F4 的最终结论，不阻断 F4 自己执行和留证。
    evidence_status = "passed"
    evidence_message = "G3 结果存在并绑定当前提交和环境"
    if g3_error:
        evidence_status, evidence_message = "unconfirmed", g3_error
    elif g3_result.get("commit") != manifest.get("commit"):
        evidence_status, evidence_message = "unconfirmed", "G3 结论未绑定当前提交"
    elif g3_result.get("environment_fingerprint") != (manifest.get("environment") or {}).get("fingerprint"):
        evidence_status, evidence_message = "unconfirmed", "G3 结论未绑定当前环境指纹"

    conclusion_status = "passed"
    conclusion_message = "G3 已放行"
    if g3_error:
        conclusion_status = "unconfirmed"
        conclusion_message = f"G3 结果不可用：{g3_error}，不得越过独立评审签发"
        blockers.append(f"G3 未执行：{g3_error}")
    elif not g3_state["ok"]:
        conclusion_status = "failed"
        conclusion_message = f"{g3_state['message']}，不得越过独立评审签发"
        blockers.append(f"G3 未放行：{g3_state['message']}")
    else:
        upstream_conditional = bool(g3_state.get("conditional"))
        conclusion_message = "G3 已通过且绑定当前提交和环境" if not upstream_conditional else g3_state["message"]
    checks.append(
        {
            "id": "UPSTREAM-G3-EVIDENCE",
            "status": evidence_status,
            "message": evidence_message,
        }
    )
    checks.append(
        {
            "id": "UPSTREAM-G3-CONCLUSION",
            "status": conclusion_status,
            "message": conclusion_message,
            "upstream_conditional": upstream_conditional,
        }
    )

    working_tree = manifest.get("working_tree", {}) or {}
    if working_tree.get("status") != "clean":
        run_status = "unconfirmed"
        run_message = f"正式 F4 要求工作树 clean，当前为 {working_tree.get('status')}"
    elif not manifest.get("commit"):
        run_status = "failed"
        run_message = "运行清单缺少提交号"
    else:
        run_status = "passed"
        run_message = "运行清单绑定提交且工作树状态为 clean"
    checks.append({"id": "RUN-IDENTITY", "status": run_status, "message": run_message})

    actual_repo = repo_root
    if actual_repo is None:
        configured = str((profile.get("repository", {}) or {}).get("path") or "").strip()
        actual_repo = Path(configured) if configured else None
    if actual_repo and actual_repo.exists():
        head = _git_value(actual_repo, "rev-parse", "HEAD")
        porcelain = _git_value(actual_repo, "status", "--porcelain")
        if not head:
            git_status = "unconfirmed"
            git_message = "无法读取当前 Git HEAD"
        elif head.lower() != str(manifest.get("commit") or "").lower():
            git_status = "failed"
            git_message = f"当前仓库 HEAD {head[:12]} 与运行提交 {str(manifest.get('commit'))[:12]} 不一致"
        elif porcelain:
            git_status = "unconfirmed"
            git_message = "当前仓库工作树存在未提交变更，不能作为正式 F4 证据"
        else:
            git_status = "passed"
            git_message = "当前仓库 HEAD 和工作树与运行清单一致"
    else:
        git_status = "unconfirmed"
        git_message = "未配置可读取的业务仓库，无法复核当前 HEAD 和工作树"
    checks.append({"id": "REPO-STATE", "status": git_status, "message": git_message})

    env_result = validate_environment_snapshot(
        environment_document,
        manifest=manifest,
        profile=profile,
        run_dir=run_dir,
    )
    checks.append({"id": "ENVIRONMENT", **env_result})

    account_result = validate_account_matrix(account_document, manifest=manifest, profile=profile)
    checks.append({"id": "ACCOUNT-MATRIX", **account_result})

    f1_result = _f1_artifacts(run_dir, manifest, profile)
    checks.append({"id": "F1-CONTRACTS", **f1_result})

    template_result = _template_integrity(profile, profile_path)
    checks.append({"id": "TEMPLATE-INTEGRITY", **template_result})

    # UPSTREAM-G3-CONCLUSION 只决定 F4 结论封顶，不参与前置条件状态计算，
    # 否则上游一次 block 就会把 VER-001 等可追溯性检查一起拉红。
    status = worst_status(
        [
            str(item.get("status"))
            for item in checks
            if item.get("status") != "skipped" and item.get("id") != "UPSTREAM-G3-CONCLUSION"
        ]
    )
    messages = [
        f"{item['id']}={item['status']}: {item['message']}"
        for item in checks
        if item.get("status") != "passed" and item.get("id") != "UPSTREAM-G3-CONCLUSION"
    ]
    if status == "passed":
        message = "F4 前置条件全部满足"
    elif status == "skipped":
        message = "F4 前置存在不适用项，不能直接判定通过"
    else:
        message = "；".join(messages)
    return {
        "status": status,
        "message": message,
        "checks": checks,
        "upstream": {
            "ok": not blockers,
            "conditional": upstream_conditional,
            "conclusion_status": conclusion_status,
            "conclusion_message": conclusion_message,
            "blockers": blockers,
        },
    }
