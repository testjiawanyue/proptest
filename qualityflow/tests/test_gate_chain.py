# -*- coding: utf-8 -*-
"""F0→F4 门禁链条端到端贯通测试。

用一个临时运行目录走完 ``init-run`` → 五个阶段结果 → ``validate-run``，
验证三件事：

1. ``conditional_pass`` 能从 G1 传到 G2、G3、G4，不再被 ``== pass`` 拦死；
2. 例外只覆盖逐项列出的检查，其余失败仍然阻断；
3. 红线、过期例外、scope 外失败在写入和校验两侧都会被拦住。

测试用真实的门禁配置和真实的 writer，只有业务证据是构造的最小样本，
因此它证明的是"机制能贯通"，不是"某个业务变更已验收"。
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
import yaml

QUALITYFLOW_ROOT = Path(__file__).resolve().parents[1]
if str(QUALITYFLOW_ROOT) not in sys.path:
    sys.path.insert(0, str(QUALITYFLOW_ROOT))

from adapters.f2_pr_selfcheck.common import evidence, write_json
from adapters.f2_pr_selfcheck.result_writer import write_stage3_result
from adapters.f3_independent_review.review_writer import write_stage4_result
from adapters.f4_layered_verification.result_writer import write_f4_result
from adapters.gate_exceptions import resolve_outcome, upstream_gate_state

RUN_ID = "20261202-120000-abcdef0-01"
CHANGE_ID = "CHAIN-SMOKE-001"
COMMIT = "abcdef0123456789abcdef0123456789abcdef01"
FINGERPRINT = "fp-chain-smoke-001"
FUTURE = (datetime.now(timezone.utc) + timedelta(days=90)).isoformat()
PAST = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()


def _load_tool() -> Any:
    """按路径加载 qualityflow 工具模块，避免依赖包名。"""
    spec = importlib.util.spec_from_file_location("qualityflow_tool", QUALITYFLOW_ROOT / "tools" / "qualityflow.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _stage_dir(run_dir: Path, manifest: dict[str, Any], flow_id: str) -> Path:
    stage = next(item for item in manifest["stages"] if item["flow_id"] == flow_id)
    return run_dir / Path(stage["result_path"]).parent


def _gate(run_dir: Path, stage: dict[str, Any]) -> dict[str, Any]:
    return yaml.safe_load((run_dir / stage["config_path"]).read_text(encoding="utf-8"))


def _ensure_artifacts(stage_dir: Path, gate: dict[str, Any]) -> None:
    """补齐门禁要求、但本测试不由 writer 产出的占位产物。"""
    for artifact in gate.get("required_artifacts", []) or []:
        name = str(artifact).rstrip("/")
        if name == "raw":
            continue
        path = stage_dir / name
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# 由贯通测试生成的占位产物\n" if name.endswith(".md") else "{}\n", encoding="utf-8")


def _identity(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": manifest["run_id"],
        "change_id": manifest["change_id"],
        "commit": manifest["commit"],
        "environment_fingerprint": manifest["environment"]["fingerprint"],
    }


def _summary(checks: list[dict[str, Any]]) -> dict[str, int]:
    keys = ("passed", "failed", "error", "unconfirmed", "not_run", "skipped")
    data = {key: sum(1 for item in checks if item["status"] == key) for key in keys}
    data["total"] = len(checks)
    return data


def _fill_manual_stage(
    *,
    run_dir: Path,
    stage: dict[str, Any],
    manifest: dict[str, Any],
    decision: str = "pass",
) -> dict[str, Any]:
    """构造 F0/F1 这类由人工写结果、没有 runner 的阶段。"""
    path = run_dir / stage["result_path"]
    stage_dir = path.parent
    raw = stage_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "manual-check.log").write_text("已人工确认\n", encoding="utf-8")
    gate = _gate(run_dir, stage)
    checks: list[dict[str, Any]] = []
    for definition in gate["checks"]:
        checks.append(
            {
                "id": definition["id"],
                "title": definition["title"],
                "status": "passed",
                "severity": definition["severity"],
                "required": bool(definition["required"]),
                "source": definition["source"],
                "executed_at": datetime.now(timezone.utc).isoformat(),
                "message": f"{definition['id']} 已人工确认",
                "evidence": [
                    evidence(
                        raw / "manual-check.log",
                        evidence_type="manual",
                        description=f"{definition['id']} 人工确认记录",
                        root=run_dir,
                    )
                ],
                "selected_attempt": "current",
            }
        )
    _ensure_artifacts(stage_dir, gate)
    result = {
        "schema_version": "1.0",
        **_identity(manifest),
        "flow_id": stage["flow_id"],
        "gate_id": stage["gate_id"],
        "module": manifest["module"],
        "working_tree": {
            "status": manifest["working_tree"]["status"],
            "diff_hash": manifest["working_tree"].get("diff_hash"),
        },
        "started_at": datetime.now(timezone.utc).isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "outcome": decision,
        "checks": checks,
        "evidence": [item for check in checks for item in check["evidence"]],
        "summary": _summary(checks),
        "decision": {
            "outcome": decision,
            "reason": "人工确认通过",
            "decided_by": "质量负责人",
            "decided_at": datetime.now(timezone.utc).isoformat(),
            "expires_at": None,
            "exception_id": None,
            "exception_scope": [],
            "exception_reason": None,
        },
        "source_refs": [],
    }
    write_json(path, result)
    (stage_dir / "result.md").write_text(f"# {stage['flow_id']} 结果\n\n结论：{decision}\n", encoding="utf-8")
    return result


def _f2_exception(scope: list[str], *, expires_at: str = FUTURE) -> dict[str, Any]:
    return {
        "exception_id": "EXC-CHAIN-001",
        "expires_at": expires_at,
        "exception_scope": scope,
        "exception_reason": "Lint 基线顺延，已人工复核新增问题为零",
        "decided_by": "贾婉月",
    }


def _run_f2(
    *,
    run_dir: Path,
    stage: dict[str, Any],
    manifest: dict[str, Any],
    unconfirmed: tuple[str, ...] = ("SELF-004",),
    exception_scope: list[str] | None = None,
    expires_at: str = FUTURE,
) -> dict[str, Any]:
    """用真实 writer 产出 F2 结论。"""
    gate = _gate(run_dir, stage)
    stage_dir = _stage_dir(run_dir, manifest, "F2")
    raw = stage_dir / "raw" / "attempt-chain"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "check.log").write_text("check ok\n", encoding="utf-8")
    log_evidence = evidence(raw / "check.log", evidence_type="command-log", description="检查日志", root=run_dir)
    checks = []
    for definition in gate["checks"]:
        status = "unconfirmed" if definition["id"] in unconfirmed else "passed"
        checks.append(
            {
                "id": definition["id"],
                "title": definition["title"],
                "status": status,
                "severity": definition["severity"],
                "required": bool(definition["required"]),
                "source": definition["source"],
                "executed_at": datetime.now(timezone.utc).isoformat(),
                "message": f"{definition['id']} {status}",
                "evidence": [log_evidence],
                "selected_attempt": "current",
            }
        )
    if exception_scope is not None:
        write_json(stage_dir / "exception.json", _f2_exception(exception_scope, expires_at=expires_at))
    result = write_stage3_result(
        run_dir=run_dir,
        stage_dir=stage_dir,
        manifest=manifest,
        gate=gate,
        check_results=checks,
        all_findings=[],
        command_results=[],
        pr_review_payload=None,
        run_notes={"startedAt": datetime.now(timezone.utc).isoformat(), "mode": "local-diff"},
    )
    _ensure_artifacts(stage_dir, gate)
    return result


def _run_f3(
    *,
    run_dir: Path,
    stage: dict[str, Any],
    manifest: dict[str, Any],
    unconfirmed: tuple[str, ...] = ("REV-006",),
    exception_scope: list[str] | None = None,
    expires_at: str = FUTURE,
) -> dict[str, Any]:
    """用真实 writer 产出 F3 结论。"""
    gate = _gate(run_dir, stage)
    stage_dir = _stage_dir(run_dir, manifest, "F3")
    raw = stage_dir / "raw" / "attempt-chain"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "review.log").write_text("review ok\n", encoding="utf-8")
    log = evidence(raw / "review.log", evidence_type="manual", description="独立评审记录", root=run_dir)
    checks = []
    for definition in gate["checks"]:
        status = "unconfirmed" if definition["id"] in unconfirmed else "passed"
        checks.append(
            {
                "id": definition["id"],
                "title": definition["title"],
                "status": status,
                "severity": definition["severity"],
                "required": bool(definition["required"]),
                "source": definition["source"],
                "executed_at": datetime.now(timezone.utc).isoformat(),
                "message": f"{definition['id']} {status}",
                "evidence": [log],
                "selected_attempt": "current",
            }
        )
    payload = {
        "decision": "conditional" if exception_scope else "allow",
        "rationale": "静态安全与证据复核完成，文件类检查留一项残余风险",
        "approver": "贾婉月",
        "conditions": ["文件哈希复核在 F4 补证"],
        "exception_id": "EXC-CHAIN-002" if exception_scope else None,
        "expires_at": expires_at if exception_scope else None,
        "exception_scope": exception_scope or [],
        "merge_recommendation": "可合并，按例外跟踪",
        "decided_at": datetime.now(timezone.utc).isoformat(),
    }
    decision = {
        "status": "passed",
        "message": "G3裁定字段完整",
        "payload": payload,
        "requested_outcome": "conditional_pass" if exception_scope else "pass",
        "evidence": [log],
    }
    result = write_stage4_result(
        run_dir=run_dir,
        stage_dir=stage_dir,
        manifest=manifest,
        gate=gate,
        checks=checks,
        findings=[],
        codeql={"findings": [], "metadata": {"tool": "semgrep"}},
        checklist={},
        decision=decision,
        notes={"startedAt": datetime.now(timezone.utc).isoformat()},
    )
    _ensure_artifacts(stage_dir, gate)
    return result


def _run_f4(
    *,
    run_dir: Path,
    stage: dict[str, Any],
    manifest: dict[str, Any],
    unconfirmed: tuple[str, ...] = ("VER-006",),
    exception_scope: list[str] | None = None,
    expires_at: str = FUTURE,
) -> dict[str, Any]:
    """用真实 writer 产出 F4 结论。"""
    gate = _gate(run_dir, stage)
    stage_dir = _stage_dir(run_dir, manifest, "F4")
    evidence_dir = run_dir / "evidence" / "api"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    api_file = evidence_dir / "oracle-chain.json"
    api_file.write_text('{"ok": true}\n', encoding="utf-8")
    api_evidence = evidence(api_file, evidence_type="api", description="Oracle 接口证据", root=run_dir)
    identity = _identity(manifest)

    source_results = {}
    for check_id in ("VER-003", "VER-004", "VER-005", "VER-006", "VER-007", "VER-008"):
        status = "unconfirmed" if check_id in unconfirmed else "passed"
        source_results[check_id] = {"status": status, "message": f"{check_id} {status}", "applicable": True}
    layers_eval = {
        "status": "passed",
        "message": "L0-L5 已按风险等级执行",
        "source_results": source_results,
        "normalized": {
            "version": "1.0",
            "current_evidence": True,
            **identity,
            "layers": [{"layer": "L0", "status": "passed", "message": "构建通过"}],
            "case_results": [],
        },
    }
    oracle_ids = ["ORD-STATE-01", "ORD-DATA-01", "ORD-FILE-01", "ORD-AUTH-01"]
    oracle_eval = {
        "status": "passed",
        "message": "4 条业务 Oracle 通过",
        "checks": {item: {"status": "passed", "message": f"{item} passed"} for item in oracle_ids},
        "normalized": {
            "version": "1.0",
            "current_evidence": True,
            **identity,
            "oracle_results": [
                {
                    "oracle_id": item,
                    "priority": "P0",
                    "status": "passed",
                    "message": f"{item} passed",
                    "evidence": [api_evidence],
                    "assertions": [{"assertion_id": f"{item}-A1", "evidence_ref": api_evidence["path"]}],
                }
                for item in oracle_ids
            ],
        },
    }
    defects_eval = {
        "status": "passed",
        "message": "无 P0/P1 缺陷",
        "normalized": {"version": "1.0", "current_evidence": True, **identity, "defects": []},
    }
    manual_eval = {
        "status": "passed",
        "message": "测试证据与延期验证项登记完整",
        "decision": None,
        "normalized": {
            "version": "1.0",
            "current_evidence": True,
            **identity,
            "deferred_validations": [],
            "exception_id": "EXC-CHAIN-003" if exception_scope else None,
            "expires_at": expires_at if exception_scope else None,
            "exception_scope": exception_scope or [],
            "rationale": "文件字段登记顺延，已人工核对内容",
            "residual_risks": [],
        },
    }
    preflight = {
        "status": "passed",
        "message": "F4 前置条件全部满足",
        "checks": [
            {"id": "UPSTREAM-G3", "status": "passed", "message": "G3 已通过", "upstream_conditional": True},
            {"id": "RUN-IDENTITY", "status": "passed", "message": "运行身份一致"},
        ],
    }
    result = write_f4_result(
        run_dir=run_dir,
        manifest=manifest,
        gate=gate,
        profile={},
        test_manifest={"id": "ORD-CHAIN"},
        preflight=preflight,
        layers_eval=layers_eval,
        oracle_eval=oracle_eval,
        defects_eval=defects_eval,
        manual_eval=manual_eval,
        environment_document={"version": "1.0", **identity},
        account_document={"version": "1.0", "users": []},
        input_provenance=[{"kind": "file", "label": "layers", "path": str(api_file)}],
    )
    _ensure_artifacts(stage_dir, gate)
    return result


def _build_chain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    f2_scope: list[str] | None = ("SELF-004",),
    f2_unconfirmed: tuple[str, ...] = ("SELF-004",),
    f2_expires: str = FUTURE,
    f3_scope: list[str] | None = ("REV-006",),
    f4_scope: list[str] | None = ("VER-006",),
) -> tuple[Any, Path, dict[str, Any]]:
    """创建一次运行并写完五个阶段结果。"""
    tool = _load_tool()
    monkeypatch.setattr(tool, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(tool, "generate_indexes", lambda root: None)
    args = argparse.Namespace(
        change_id=CHANGE_ID,
        title="门禁链条贯通验证",
        module="order-management",
        risk_level="P0",
        commit=COMMIT,
        base_commit=None,
        working_tree="clean",
        diff_hash=None,
        working_tree_summary=None,
        environment_name="local",
        environment_fingerprint=FINGERPRINT,
        author="作者甲",
        executor="执行乙",
        reviewer="评审丙",
        approver="审批丁",
        created_by="贯通测试",
        run_id=RUN_ID,
    )
    assert tool.init_run(args) == 0
    run_dir = tool.RUNS_DIR / CHANGE_ID / RUN_ID
    manifest = tool.read_json(run_dir / "run-manifest.json")
    stages = {item["flow_id"]: item for item in manifest["stages"]}

    _fill_manual_stage(run_dir=run_dir, stage=stages["F0"], manifest=manifest)
    _fill_manual_stage(run_dir=run_dir, stage=stages["F1"], manifest=manifest)
    _run_f2(
        run_dir=run_dir,
        stage=stages["F2"],
        manifest=manifest,
        unconfirmed=f2_unconfirmed,
        exception_scope=f2_scope,
        expires_at=f2_expires,
    )
    _run_f3(run_dir=run_dir, stage=stages["F3"], manifest=manifest, exception_scope=f3_scope)
    _run_f4(run_dir=run_dir, stage=stages["F4"], manifest=manifest, exception_scope=f4_scope)
    return tool, run_dir, manifest


def _stage_result(run_dir: Path, flow_id: str) -> dict[str, Any]:
    path = next(run_dir.glob(f"stages/{flow_id.lower()}*/result.json"))
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_full_chain_passes_with_conditional_gates(tmp_path, monkeypatch, capsys):
    """F0→F4 全链路在逐项例外下应通过 validate-run。"""
    tool, run_dir, _ = _build_chain(tmp_path, monkeypatch)

    assert _stage_result(run_dir, "F2")["outcome"] == "conditional_pass"
    assert _stage_result(run_dir, "F3")["outcome"] == "conditional_pass"
    assert _stage_result(run_dir, "F4")["outcome"] == "conditional_pass"

    exit_code = tool.validate_run(argparse.Namespace(run_dir=str(run_dir)))
    output = capsys.readouterr().out
    assert exit_code == 0, output
    assert "[运行校验通过]" in output
    for flow in ("F0/G0", "F1/G1", "F2/G2", "F3/G3", "F4/G4"):
        assert flow in output


def test_redline_in_scope_blocks_stage(tmp_path, monkeypatch):
    """红线检查被写进例外范围时必须阻断，而不是条件通过。"""
    tool, run_dir, manifest = _build_chain(
        tmp_path,
        monkeypatch,
        f2_scope=["SELF-007"],
        f2_unconfirmed=("SELF-007",),
    )
    result = _stage_result(run_dir, "F2")
    assert result["outcome"] == "block"
    assert "红线" in result["decision"]["reason"]


def test_exception_must_cover_every_unpassed_check(tmp_path, monkeypatch):
    """scope 之外的必需检查仍未通过时只能阻断。"""
    _, run_dir, _ = _build_chain(
        tmp_path,
        monkeypatch,
        f2_scope=["SELF-004"],
        f2_unconfirmed=("SELF-004", "ARCH-001"),
    )
    assert _stage_result(run_dir, "F2")["outcome"] == "block"


def test_expired_exception_blocks_stage(tmp_path, monkeypatch):
    """过期例外不能放行。"""
    _, run_dir, _ = _build_chain(tmp_path, monkeypatch, f2_expires=PAST)
    assert _stage_result(run_dir, "F2")["outcome"] == "block"


def test_validate_run_rejects_scope_that_hides_failure(tmp_path, monkeypatch, capsys):
    """把结论改成条件通过、却把未通过项留在 scope 之外时，validate-run 必须报错。"""
    tool, run_dir, _ = _build_chain(tmp_path, monkeypatch)
    path = next(run_dir.glob("stages/f2*/result.json"))
    result = yaml.safe_load(path.read_text(encoding="utf-8"))
    result["decision"]["exception_scope"] = ["SELF-005"]
    write_json(path, result)

    exit_code = tool.validate_run(argparse.Namespace(run_dir=str(run_dir)))
    output = capsys.readouterr().out
    assert exit_code == 1
    assert "不在例外范围" in output


def test_validate_run_rejects_redline_exception(tmp_path, monkeypatch, capsys):
    """即使把 result.json 手改成红线豁免，validate-run 也要拦住。"""
    tool, run_dir, _ = _build_chain(tmp_path, monkeypatch)
    path = next(run_dir.glob("stages/f2*/result.json"))
    result = yaml.safe_load(path.read_text(encoding="utf-8"))
    for check in result["checks"]:
        if check["id"] == "SELF-007":
            check["status"] = "failed"
    result["summary"] = _summary(result["checks"])
    result["decision"]["exception_scope"] = ["SELF-004", "SELF-007"]
    write_json(path, result)

    exit_code = tool.validate_run(argparse.Namespace(run_dir=str(run_dir)))
    output = capsys.readouterr().out
    assert exit_code == 1
    assert "红线" in output


def test_upstream_accepts_valid_conditional_and_rejects_expired():
    """上游放行规则：有效条件通过放行，过期或不带例外的条件通过拒绝。"""
    gate = {"checks": [{"id": "SELF-007", "redline": True}]}
    valid = {
        "outcome": "conditional_pass",
        "decision": {
            "exception_id": "EXC-1",
            "expires_at": FUTURE,
            "exception_scope": ["SELF-004"],
        },
    }
    assert upstream_gate_state(valid, gate=gate)["ok"] is True

    expired = {
        "outcome": "conditional_pass",
        "decision": {"exception_id": "EXC-1", "expires_at": PAST, "exception_scope": ["SELF-004"]},
    }
    assert upstream_gate_state(expired, gate=gate)["ok"] is False

    missing = {"outcome": "conditional_pass", "decision": {"expires_at": FUTURE, "exception_scope": ["SELF-004"]}}
    assert upstream_gate_state(missing, gate=gate)["ok"] is False

    redline = {
        "outcome": "conditional_pass",
        "decision": {"exception_id": "EXC-1", "expires_at": FUTURE, "exception_scope": ["SELF-007"]},
    }
    assert upstream_gate_state(redline, gate=gate)["ok"] is False


def test_resolve_outcome_keeps_error_unwaivable():
    """工具 error 不允许被例外洗成通过。"""
    resolved = resolve_outcome(
        status_by_id={"SELF-002": "error"},
        required_ids={"SELF-002"},
        decision={"exception_id": "EXC-1", "expires_at": FUTURE, "exception_scope": ["SELF-002"]},
        redline=set(),
    )
    assert resolved["outcome"] == "block"
