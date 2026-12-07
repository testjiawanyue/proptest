# -*- coding: utf-8 -*-
"""F4 分层验证运行器。

运行器负责编排和证据裁决，不直接编写订单业务测试。测试执行可由 Maven、Node
test、WebAuto、auto-explore、API/DB 探针或人工验收产生，再以标准 JSON 输入 F4。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from adapters.f2_pr_selfcheck.common import read_json, read_yaml
from .defect_classifier import evaluate_defects
from .f4_common import load_document, resolve_configured_path
from .layer_evaluator import evaluate_layers
from .manifest_adapter import validate_test_manifest
from .manual_acceptance import evaluate_manual_acceptance
from .oracle_evaluator import evaluate_oracles
from .preflight import run_preflight
from .result_writer import write_f4_result


def _stage(manifest: dict[str, Any], flow_id: str) -> dict[str, Any] | None:
    """查找阶段。"""
    return next((item for item in manifest.get("stages", []) if item.get("flow_id") == flow_id), None)


def _load_inputs(args: argparse.Namespace) -> dict[str, Any]:
    """加载 F4 运行配置和外部输入。"""
    run_dir = Path(args.run_dir).resolve()
    manifest_path = run_dir / "run-manifest.json"
    if not manifest_path.exists():
        raise ValueError(f"运行清单不存在：{manifest_path}")
    manifest = read_json(manifest_path)
    stage = _stage(manifest, "F4")
    if not stage:
        raise ValueError("运行清单缺少 F4 阶段")
    gate_path = run_dir / str(stage.get("config_path") or "")
    if not gate_path.exists():
        raise ValueError(f"F4 门禁配置不存在：{gate_path}")
    gate = read_yaml(gate_path)
    if gate.get("id") != "G4" or gate.get("flow") != "F4":
        raise ValueError("F4 运行器只能执行 F4/G4 配置")

    profile_path = Path(args.profile).resolve() if args.profile else run_dir / "config-snapshot" / "f4-profile.yaml"
    if not profile_path.exists():
        raise ValueError(f"F4 配置档不存在：{profile_path}")
    profile = read_yaml(profile_path)
    if profile.get("module") != manifest.get("module"):
        raise ValueError("F4 配置档模块与运行清单不一致")

    manifest_path_config = (
        Path(args.test_manifest).resolve()
        if args.test_manifest
        else run_dir / "config-snapshot" / "f4-test-manifest.json"
    )
    if not manifest_path_config.exists():
        raise ValueError(f"F4 测试清单不存在：{manifest_path_config}")
    test_manifest = read_json(manifest_path_config)

    configured_oracle = str((profile.get("oracle_policy", {}) or {}).get("source") or "")
    snapshot_f4 = run_dir / "config-snapshot" / "f4"
    oracle_source_path: Path | None = None
    if args.oracle_source:
        oracle_source_path = Path(args.oracle_source).resolve()
    else:
        # 优先用本次运行快照内的同名 Oracle 文件：profile 中的相对路径在快照目录下会失效，
        # 且不同模块的 Oracle 文件名不同，不能回退到固定的订单文件名。
        if configured_oracle and snapshot_f4.is_dir():
            snapshot_oracle = snapshot_f4 / Path(configured_oracle).name
            if snapshot_oracle.exists():
                oracle_source_path = snapshot_oracle
        if oracle_source_path is None or not oracle_source_path.exists():
            oracle_source_path = resolve_configured_path(configured_oracle, profile_path.parent)
    oracle_source = read_json(oracle_source_path) if oracle_source_path and oracle_source_path.exists() else None

    stage_dir = run_dir / "stages" / "f4-layered-verification"
    input_dir = stage_dir / "inputs"
    defaults = {
        "environment_file": input_dir / "environment-snapshot.json",
        "account_matrix_file": input_dir / "account-matrix.json",
        "layers_file": input_dir / "layers.json",
        "oracle_results_file": input_dir / "oracle-results.json",
        "defects_file": input_dir / "defects.json",
        "manual_acceptance_file": input_dir / "manual-acceptance.json",
    }
    values = {
        "environment_file": args.environment_file,
        "account_matrix_file": args.account_matrix_file,
        "layers_file": args.layers_file,
        "oracle_results_file": args.oracle_results_file,
        "defects_file": args.defects_file,
        "manual_acceptance_file": args.manual_acceptance_file,
    }
    documents: dict[str, Any] = {}
    provenance: list[dict[str, Any]] = []
    for key, default_path in defaults.items():
        value = values[key]
        if not value and default_path.exists():
            value = str(default_path)
        document, source = load_document(value, run_dir=run_dir, base_dir=run_dir, label=key)
        documents[key] = document
        if source:
            provenance.append(source)
    return {
        "run_dir": run_dir,
        "manifest": manifest,
        "stage": stage,
        "gate": gate,
        "gate_path": gate_path,
        "profile": profile,
        "profile_path": profile_path,
        "test_manifest_path": manifest_path_config,
        "test_manifest": test_manifest,
        "oracle_source": oracle_source,
        "oracle_source_path": oracle_source_path,
        "documents": documents,
        "provenance": provenance,
        "stage_dir": stage_dir,
    }


def _validate_profile(profile: dict[str, Any], gate: dict[str, Any], test_manifest: dict[str, Any], module: str) -> list[str]:
    """校验 F4 配置和测试目录。"""
    errors: list[str] = []
    for key in (
        "version",
        "id",
        "module",
        "mode_default",
        "repository",
        "risk_layers",
        "source_checks",
        "environment",
        "accounts",
        "preflight",
        "oracle_policy",
        "defect_policy",
        "manual_acceptance",
        "outputs",
    ):
        if key not in profile:
            errors.append(f"F4 配置缺少字段 {key}")
    required_oracles = list((profile.get("oracle_policy", {}) or {}).get("required_ids", []) or [])
    if not required_oracles:
        errors.append("F4 配置缺少 oracle_policy.required_ids")
    # 模块级 Oracle 由 profile.oracle_policy.required_ids 声明，运行器按模板动态展开为检查项；
    # 不再要求全局 G4 门禁预先列出每个模块的 Oracle，避免新增模块时必须改全局门禁。
    redline_oracles = [str(item) for item in ((profile.get("oracle_policy", {}) or {}).get("redline_ids", []) or [])]
    unknown_redline = [item for item in redline_oracles if item not in required_oracles]
    if unknown_redline:
        errors.append(f"oracle_policy.redline_ids 必须是 required_ids 的子集：{', '.join(unknown_redline)}")
    errors.extend(validate_test_manifest(test_manifest, module=module, profile=profile))
    return errors


def run_f4(args: argparse.Namespace) -> int:
    """执行 F4 编排、评估和结果写入。"""
    try:
        loaded = _load_inputs(args)
    except Exception as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2

    manifest = loaded["manifest"]
    profile = loaded["profile"]
    gate = loaded["gate"]
    test_manifest = loaded["test_manifest"]
    errors = _validate_profile(profile, gate, test_manifest, str(manifest.get("module")))
    if errors:
        print("[F4 配置校验失败]")
        for item in errors:
            print(f"  - {item}")
        return 1
    if args.validate_only:
        print("[F4 配置检查通过]")
        print(f"  运行目录：{loaded['run_dir']}")
        print(f"  门禁配置：{loaded['gate_path']}")
        print(f"  F4 配置档：{loaded['profile_path']}")
        print(f"  测试清单：{loaded['test_manifest_path']}")
        print(f"  测试案例：{len(test_manifest.get('cases', []))}")
        print(f"  必需 Oracle：{', '.join((profile.get('oracle_policy') or {}).get('required_ids', []))}")
        return 0

    documents = loaded["documents"]
    repo_root = Path(args.repo_root).resolve() if args.repo_root else None
    preflight = run_preflight(
        run_dir=loaded["run_dir"],
        manifest=manifest,
        profile=profile,
        profile_path=loaded["profile_path"],
        environment_document=documents.get("environment_file"),
        account_document=documents.get("account_matrix_file"),
        repo_root=repo_root,
    )
    layers_eval = evaluate_layers(
        documents.get("layers_file"),
        manifest=manifest,
        test_manifest=test_manifest,
        profile=profile,
        run_dir=loaded["run_dir"],
    )
    oracle_policy = profile.get("oracle_policy", {}) or {}
    oracle_eval = evaluate_oracles(
        source_document=loaded["oracle_source"],
        results_document=documents.get("oracle_results_file"),
        required_ids=[str(item) for item in oracle_policy.get("required_ids", []) or []],
        optional_ids=[str(item) for item in oracle_policy.get("optional_ids", []) or []],
        manifest=manifest,
        run_dir=loaded["run_dir"],
    )
    defects_eval = evaluate_defects(documents.get("defects_file"))
    manual_eval = evaluate_manual_acceptance(
        documents.get("manual_acceptance_file"),
        manifest=manifest,
        profile=profile,
        run_dir=loaded["run_dir"],
    )
    output_dir = loaded["stage_dir"] / "preview" if args.preview else None
    result = write_f4_result(
        run_dir=loaded["run_dir"],
        manifest=manifest,
        gate=gate,
        profile=profile,
        test_manifest=test_manifest,
        preflight=preflight,
        layers_eval=layers_eval,
        oracle_eval=oracle_eval,
        defects_eval=defects_eval,
        manual_eval=manual_eval,
        environment_document=documents.get("environment_file"),
        account_document=documents.get("account_matrix_file"),
        input_provenance=loaded["provenance"],
        output_dir=output_dir,
    )
    result_path = (output_dir or loaded["stage_dir"]) / "result.json"
    print(f"[F4 结果已写入] {result_path}")
    print(f"  结论：{result.get('outcome')}")
    summary = result.get("summary", {}) or {}
    print(
        "  检查：{passed} passed / {failed} failed / {unconfirmed} unconfirmed / {not_run} not_run".format(
            passed=summary.get("passed", 0),
            failed=summary.get("failed", 0),
            unconfirmed=summary.get("unconfirmed", 0),
            not_run=summary.get("not_run", 0),
        )
    )
    if args.preview:
        print("  注意：preview 产物不是正式 F4 证据，不会替代 stages/f4-layered-verification/result.json")
        return 0
    return 0 if result.get("outcome") in {"pass", "conditional_pass"} else 1
