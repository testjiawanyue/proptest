#!/usr/bin/env python3
r"""qualityflow 前五流程配置、运行目录和索引工具。

只操作 E:\proptest\qualityflow，不导入或修改 prop_new 业务代码。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
CONFIG_DIR = ROOT / "config"
SCHEMA_DIR = ROOT / "schemas"
TEMPLATE_DIR = ROOT / "templates"
RUNS_DIR = ROOT / "runs"

from adapters.gate_exceptions import evaluate_exception, redline_ids  # noqa: E402  (依赖上方 sys.path 注入)
from adapters.findings_ledger import write_findings  # noqa: E402

FLOW_IDS = ["F0", "F1", "F2", "F3", "F4"]
GATE_IDS = ["G0", "G1", "G2", "G3", "G4"]
CHECK_STATUSES = {"passed", "failed", "error", "unconfirmed", "not_run", "skipped"}
OUTCOMES = {"pass", "conditional_pass", "block", "waive", "pending", "not_run", "error"}
RISK_LEVELS = {"P0", "P1", "P2", "P3"}
SAFE_ID = re.compile(r"^[A-Za-z0-9._-]+$")
CHECK_ID = re.compile(r"^[A-Z][A-Z0-9-]*$")


def now_iso() -> str:
    """返回带本地时区偏移的 ISO 时间，优先使用 Asia/Shanghai。"""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")
    except Exception:
        return datetime.now().astimezone().isoformat(timespec="seconds")


def read_json(path: Path) -> Any:
    """读取 UTF-8 JSON，失败时抛出带路径的异常。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"无法读取 JSON：{path}：{exc}") from exc


def write_json(path: Path, value: Any) -> None:
    """使用 UTF-8、无 BOM、两空格缩进写入 JSON。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_yaml(path: Path) -> Any:
    """读取 UTF-8 YAML。"""
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"无法读取 YAML：{path}：{exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"YAML 顶层必须是对象：{path}")
    return value


def write_text(path: Path, value: str) -> None:
    """使用 UTF-8、无 BOM 写入文本。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8", newline="\n")


def sha256_file(path: Path) -> str:
    """计算文件 SHA-256。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_hash(snapshot_dir: Path) -> str:
    """按相对路径和文件摘要计算配置快照哈希。"""
    digest = hashlib.sha256()
    for path in sorted(item for item in snapshot_dir.rglob("*") if item.is_file()):
        rel = path.relative_to(snapshot_dir).as_posix().encode("utf-8")
        digest.update(rel)
        digest.update(b"\0")
        digest.update(bytes.fromhex(sha256_file(path)))
        digest.update(b"\n")
    return digest.hexdigest()


def check_safe_id(value: str, label: str) -> None:
    """拒绝可能造成目录穿越的标识符。"""
    if not value or not SAFE_ID.fullmatch(value):
        raise ValueError(f"{label} 只能包含字母、数字、点、下划线和短横线：{value!r}")


def resolve_config_ref(base: Path, value: str) -> Path:
    """按配置文件所在目录解析相对路径。"""
    path = Path(value)
    if path.is_absolute():
        return path
    return (base / path).resolve()


def gate_files_from_pipeline(pipeline: dict[str, Any]) -> list[tuple[dict[str, Any], Path]]:
    """读取 pipeline 中声明的五个门禁配置。"""
    result: list[tuple[dict[str, Any], Path]] = []
    for flow in pipeline.get("flows", []):
        path = resolve_config_ref(CONFIG_DIR, str(flow.get("config", "")))
        result.append((flow, path))
    return result


def validate_config(args: argparse.Namespace) -> int:
    """校验配置、Schema、模板和关键本地引用。"""
    errors: list[str] = []
    warnings: list[str] = []

    pipeline_path = CONFIG_DIR / "pipeline.yaml"
    try:
        pipeline = read_yaml(pipeline_path)
    except Exception as exc:
        print(f"[错误] {exc}")
        return 1

    if pipeline.get("version") != 1:
        errors.append("pipeline.yaml 的 version 必须为 1")
    scope = pipeline.get("current_scope", {})
    if scope.get("flows") != FLOW_IDS:
        errors.append(f"current_scope.flows 必须为 {FLOW_IDS}")
    if scope.get("gates") != GATE_IDS:
        errors.append(f"current_scope.gates 必须为 {GATE_IDS}")

    flows = pipeline.get("flows", [])
    if [item.get("id") for item in flows] != FLOW_IDS:
        errors.append(f"pipeline.flows 必须按顺序覆盖 {FLOW_IDS}")

    all_check_ids: dict[str, str] = {}
    gate_docs: dict[str, dict[str, Any]] = {}
    for flow, gate_path in gate_files_from_pipeline(pipeline):
        flow_id = flow.get("id")
        gate_id = flow.get("gate")
        if gate_id not in GATE_IDS:
            errors.append(f"{flow_id} 的 gate 非法：{gate_id}")
        if not gate_path.exists():
            errors.append(f"门禁配置不存在：{gate_path}")
            continue
        try:
            gate = read_yaml(gate_path)
        except Exception as exc:
            errors.append(str(exc))
            continue
        gate_docs[str(gate.get("id"))] = gate
        if gate.get("flow") != flow_id:
            errors.append(f"{gate_path.name} 的 flow 与 pipeline 不一致")
        if gate.get("id") != gate_id:
            errors.append(f"{gate_path.name} 的 id 与 pipeline 不一致")
        if gate_id == "G2":
            if gate.get("version") != 2:
                errors.append("G2必须是阶段3 v2配置")
            execution = gate.get("execution", {}) or {}
            if execution.get("unit_tests") != "deferred_to_F4":
                errors.append("G2必须声明unit_tests: deferred_to_F4")
            check_ids = {str(item.get("id")) for item in gate.get("checks", [])}
            if "AI-001" not in check_ids:
                errors.append("G2必须保留配置化外部评审检查AI-001")
            ai_check = next((item for item in gate.get("checks", []) if item.get("id") == "AI-001"), {})
            if ai_check.get("adapter") != "external-review":
                errors.append("G2/AI-001必须使用external-review适配器")
        if gate_id == "G3":
            if gate.get("version") != 2:
                errors.append("G3必须是阶段4 v2配置")
            check_ids = {str(item.get("id")) for item in gate.get("checks", [])}
            required_ids = {"REV-001", "REV-002", "REV-003", "REV-004", "REV-005", "REV-006", "REV-007", "REV-008", "REV-009", "REV-010", "REV-011"}
            if check_ids != required_ids:
                errors.append(f"G3检查项必须为REV-001至REV-011，实际：{sorted(check_ids)}")
            execution = gate.get("execution", {}) or {}
            if execution.get("codeql_location") != "local-windows-cli":
                errors.append("G3必须声明codeql_location: local-windows-cli")
            if execution.get("cnb_online_build") is not False:
                errors.append("G3必须明确暂不依赖CNB线上构建")
        if gate_id == "G4":
            if gate.get("version") != 1:
                errors.append("G4必须是分层验证v1配置")
            check_ids = {str(item.get("id")) for item in gate.get("checks", [])}
            # 业务 Oracle 属模块级配置（config/profiles/<module>-f4.yaml 的 oracle_policy），
            # G4 只声明 VER-* 通用检查；仍携带 oracles.required_ids 的旧配置按并集兼容。
            legacy_oracle_ids = {
                str(item) for item in (gate.get("oracles", {}) or {}).get("required_ids", []) or []
            }
            expected_ids = {f"VER-{index:03d}" for index in range(1, 11)} | legacy_oracle_ids
            missing = sorted(expected_ids - check_ids)
            extra = sorted(check_ids - expected_ids)
            if missing or extra:
                errors.append(
                    "G4检查项必须为VER-001至VER-010（业务Oracle由模块profile声明）；"
                    f"缺少 {missing or '-'}，多余 {extra or '-'}"
                )
            if "defects.json" not in set(gate.get("required_artifacts", []) or []):
                errors.append("G4必须以defects.json作为失败分类主产物")
        if gate.get("initial_mode") not in {
            "shadow",
            "shadow-deterministic",
            "manual-blocking-with-automatic-shadow",
            "automatic-evidence-check",
        }:
            errors.append(f"{gate_id} 的 initial_mode 未知")
        checks = gate.get("checks", [])
        if not isinstance(checks, list) or not checks:
            errors.append(f"{gate_id} 没有检查项")
            continue
        for check in checks:
            check_id = str(check.get("id", ""))
            if not CHECK_ID.fullmatch(check_id):
                errors.append(f"{gate_id} 的检查 ID 非法：{check_id!r}")
            if check_id in all_check_ids:
                errors.append(f"检查 ID 重复：{check_id}，同时出现在 {all_check_ids[check_id]} 和 {gate_id}")
            all_check_ids[check_id] = gate_id
            for key in ("title", "required", "severity", "source", "adapter"):
                if key not in check:
                    errors.append(f"{gate_id}/{check_id} 缺少字段 {key}")
            if check.get("severity") not in {"blocking", "advisory", "info"}:
                errors.append(f"{gate_id}/{check_id} 的 severity 非法")
            if check.get("source") not in {"automated", "manual", "ai", "hybrid"}:
                errors.append(f"{gate_id}/{check_id} 的 source 非法")
            if "redline" in check and not isinstance(check.get("redline"), bool):
                errors.append(f"{gate_id}/{check_id} 的 redline 必须为布尔值")

    if set(gate_docs) != set(GATE_IDS):
        errors.append(f"门禁集合不完整：实际 {sorted(gate_docs)}")

    module_dir = CONFIG_DIR / "modules"
    module_paths = sorted(module_dir.glob("*.yaml"))
    if not module_paths:
        errors.append(f"没有任何模块配置：{module_dir}")
    module_config = module_paths[0] if module_paths else module_dir / "order-management.yaml"
    for module_config in module_paths:
        try:
            module = read_yaml(module_config)
            module_id = str(module.get("id") or "")
            if module_id != module_config.stem:
                errors.append(f"{module_config.name} 的 id 必须与文件名一致：{module_id}")
            features = [str(item.get("id")) for item in module.get("features", []) or []]
            if not features:
                errors.append(f"{module_id} 没有任何 Feature")
            # 必保 Feature 由模块自己声明，工具不再写死某个业务模块的清单。
            guard_features = {str(item) for item in module.get("guard_features", []) or []}
            missing = sorted(guard_features - set(features))
            if missing:
                errors.append(f"{module_id} 缺少必保 Feature：{missing}")
            for feature in module.get("features", []):
                for key in ("spec", "validation"):
                    ref = feature.get(key)
                    if ref:
                        path = resolve_config_ref(module_config.parent, ref)
                        if not path.exists():
                            warnings.append(f"模块引用不存在：{path}")
            stage3 = module.get("stage3", {}) if isinstance(module, dict) else {}
            stage3_ref = stage3.get("profile") if isinstance(stage3, dict) else None
            if not stage3_ref:
                errors.append(f"{module_id} 缺少 stage3.profile")
            else:
                stage3_profile_path = resolve_config_ref(module_config.parent, str(stage3_ref))
                if not stage3_profile_path.exists():
                    errors.append(f"阶段3配置档不存在：{stage3_profile_path}")
                else:
                    stage3_profile = read_yaml(stage3_profile_path)
                    for key in ("version", "id", "module", "mode_default", "repository", "scope", "commands", "semgrep", "external_review", "architecture", "self_review", "outputs"):
                        if key not in stage3_profile:
                            errors.append(f"阶段3配置缺少字段 {key}：{stage3_profile_path}")
                    if stage3_profile.get("module") != module_id:
                        errors.append("阶段3配置的module与模块配置不一致")
                    external = stage3_profile.get("external_review", {}) or {}
                    providers = set(external.get("providers", []) or [])
                    if not {"coderabbit", "cnb-codebuddy"}.issubset(providers):
                        errors.append("阶段3外部评审必须同时支持coderabbit和cnb-codebuddy")

            stage4 = module.get("stage4", {}) if isinstance(module, dict) else {}
            stage4_ref = stage4.get("profile") if isinstance(stage4, dict) else None
            if not stage4_ref:
                errors.append(f"{module_id} 缺少 stage4.profile")
            else:
                stage4_profile_path = resolve_config_ref(module_config.parent, str(stage4_ref))
                if not stage4_profile_path.exists():
                    errors.append(f"阶段4配置档不存在：{stage4_profile_path}")
                else:
                    stage4_profile = read_yaml(stage4_profile_path)
                    for key in ("version", "id", "module", "mode_default", "repository", "review_checklist", "static_security", "codeql", "outputs"):
                        if key not in stage4_profile:
                            errors.append(f"阶段4配置缺少字段 {key}：{stage4_profile_path}")
                    if stage4_profile.get("module") != module_id:
                        errors.append("阶段4配置的module与模块配置不一致")
                    static_security = stage4_profile.get("static_security", {}) or {}
                    if static_security.get("tool") not in {"semgrep", "codeql"}:
                        errors.append("阶段4 static_security.tool 必须为 semgrep 或 codeql")
                    if static_security.get("tool") == "semgrep" and not static_security.get("configs"):
                        errors.append("阶段4使用 Semgrep 时必须声明扫描规则集 configs")
                    codeql = stage4_profile.get("codeql", {}) or {}
                    for key in ("enabled", "license_confirmed", "executable", "language", "source_root", "query_suite", "query_pack_version", "require_query_pack_version", "blocking_severities", "build"):
                        if key not in codeql:
                            errors.append(f"阶段4CodeQL配置缺少字段 {key}")
                    if codeql.get("language") != "java":
                        warnings.append("阶段4CodeQL当前只将Java后端作为必扫语言")

            f4 = module.get("f4", {}) if isinstance(module, dict) else {}
            f4_profile_ref = f4.get("profile") if isinstance(f4, dict) else None
            f4_manifest_ref = f4.get("test_manifest") if isinstance(f4, dict) else None
            if not f4_profile_ref:
                errors.append(f"{module_id} 缺少 f4.profile")
            if not f4_manifest_ref:
                errors.append(f"{module_id} 缺少 f4.test_manifest")
            if f4_profile_ref:
                f4_profile_path = resolve_config_ref(module_config.parent, str(f4_profile_ref))
                if not f4_profile_path.exists():
                    errors.append(f"F4配置档不存在：{f4_profile_path}")
                else:
                    f4_profile = read_yaml(f4_profile_path)
                    for key in ("version", "id", "module", "mode_default", "repository", "risk_layers", "source_checks", "environment", "accounts", "preflight", "oracle_policy", "defect_policy", "manual_acceptance", "outputs"):
                        if key not in f4_profile:
                            errors.append(f"F4配置缺少字段 {key}：{f4_profile_path}")
                    if f4_profile.get("module") != module_id:
                        errors.append("F4配置的module与模块配置不一致")
                    if set((f4_profile.get("risk_layers") or {})) != RISK_LEVELS:
                        errors.append("F4配置必须覆盖P0-P3风险层级映射")
                    source_checks = f4_profile.get("source_checks", {}) or {}
                    expected_sources = {"VER-003", "VER-004", "VER-005", "VER-006", "VER-007", "VER-008"}
                    if set(source_checks) != expected_sources:
                        errors.append("F4配置source_checks必须覆盖VER-003至VER-008")
                    required_oracles = [str(item) for item in (f4_profile.get("oracle_policy", {}) or {}).get("required_ids", [])]
                    module_oracles = [str(item) for item in f4.get("required_oracle_ids", []) or []]
                    if not required_oracles:
                        errors.append("F4配置缺少必需Oracle")
                    if module_oracles and set(required_oracles) != set(module_oracles):
                        errors.append("F4配置与模块配置的required_oracle_ids不一致")
                    oracle_ref = str((f4_profile.get("oracle_policy", {}) or {}).get("source") or "")
                    oracle_path = resolve_config_ref(f4_profile_path.parent, oracle_ref) if oracle_ref else None
                    if oracle_path is None or not oracle_path.exists():
                        errors.append(f"F4 Oracle源不存在：{oracle_path}")
                    else:
                        oracle_doc = read_json(oracle_path)
                        defined_ids = {str(item.get("id")) for item in oracle_doc.get("oracles", []) or []}
                        missing_oracles = sorted(set(required_oracles) - defined_ids)
                        if missing_oracles:
                            errors.append(f"F4 Oracle源缺少必需定义：{', '.join(missing_oracles)}")
                    baseline_ref = str(((f4_profile.get("preflight", {}) or {}).get("template_integrity", {}) or {}).get("baseline_file") or "")
                    baseline_path = resolve_config_ref(f4_profile_path.parent, baseline_ref) if baseline_ref else None
                    if baseline_path is None or not baseline_path.exists():
                        errors.append(f"F4模板完整性基线不存在：{baseline_path}")
                    else:
                        baseline = read_json(baseline_path)
                        if not isinstance(baseline.get("templates"), list) or not baseline.get("templates"):
                            errors.append("F4模板完整性基线没有模板项")
            if f4_manifest_ref:
                f4_manifest_path = resolve_config_ref(module_config.parent, str(f4_manifest_ref))
                if not f4_manifest_path.exists():
                    errors.append(f"F4测试清单不存在：{f4_manifest_path}")
                elif f4_profile_ref and f4_profile_path.exists():
                    if str(ROOT) not in sys.path:
                        sys.path.insert(0, str(ROOT))
                    from adapters.f4_layered_verification.manifest_adapter import validate_test_manifest

                    manifest_errors = validate_test_manifest(
                        read_json(f4_manifest_path),
                        module=module_id,
                        profile=f4_profile,
                    )
                    errors.extend(manifest_errors)
        except Exception as exc:
            errors.append(str(exc))

    profile = CONFIG_DIR / "profiles" / "shadow-first.yaml"
    if not profile.exists():
        errors.append(f"首轮配置档不存在：{profile}")
    else:
        try:
            profile_doc = read_yaml(profile)
            if set(profile_doc.get("gate_overrides", {})) != set(GATE_IDS):
                errors.append("shadow-first.yaml 必须覆盖 G0-G4")
        except Exception as exc:
            errors.append(str(exc))

    for schema in sorted(SCHEMA_DIR.glob("*.json")):
        try:
            doc = read_json(schema)
            if "$schema" not in doc:
                errors.append(f"Schema 缺少 $schema：{schema.name}")
        except Exception as exc:
            errors.append(str(exc))

    for template in sorted(TEMPLATE_DIR.rglob("*.json")):
        try:
            read_json(template)
        except Exception as exc:
            errors.append(str(exc))

    for path in sorted(TEMPLATE_DIR.rglob("*.md")):
        if not path.read_text(encoding="utf-8").strip():
            errors.append(f"模板为空：{path}")

    # ---- 业务 Oracle 注册表校验（治理资产并入后新增）----
    registry_path = CONFIG_DIR / "oracles" / "registry.yaml"
    if not registry_path.exists():
        errors.append(f"Oracle 注册表不存在：{registry_path}")
    else:
        try:
            registry = read_yaml(registry_path)
            registered = {str(item.get("id")): item for item in registry.get("oracles", []) or []}
            if not registered:
                errors.append("Oracle 注册表没有登记任何 Oracle")
            seen_in_files: dict[str, set[str]] = {}
            for oracle_id, entry in registered.items():
                rel = str(entry.get("file") or "")
                if not rel:
                    errors.append(f"Oracle {oracle_id} 未声明 file")
                    continue
                oracle_file = registry_path.parent / rel
                if not oracle_file.exists():
                    errors.append(f"Oracle {oracle_id} 的文件不存在：{oracle_file}")
                    continue
                doc = read_json(oracle_file)
                items = doc.get("oracles", []) or []
                ids = {str(item.get("id")) for item in items}
                seen_in_files.setdefault(oracle_file.name, set()).update(ids)
                if oracle_id not in ids:
                    errors.append(f"Oracle {oracle_id} 在 {oracle_file.name} 中不存在")
                    continue
                actual = next(
                    (len(item.get("requiredAssertions", []) or []) for item in items if str(item.get("id")) == oracle_id),
                    None,
                )
                expected = entry.get("assertions")
                if isinstance(expected, int) and actual is not None and expected != actual:
                    errors.append(f"Oracle {oracle_id} 断言数登记 {expected}，实际 {actual}")
                for gap in entry.get("known_gaps", []) or []:
                    if not str(gap.get("reason") or "").strip():
                        errors.append(f"Oracle {oracle_id} 的已知缺口 {gap.get('assertion')} 缺少 reason")
            for name, ids in seen_in_files.items():
                for extra in sorted(ids - set(registered)):
                    errors.append(f"{name} 中的 Oracle {extra} 未在注册表登记")
            for module_file in sorted((CONFIG_DIR / "modules").glob("*.yaml")):
                module_doc = read_yaml(module_file)
                for oid in (module_doc.get("oracles", {}) or {}).get("required_ids", []) or []:
                    if str(oid) not in registered:
                        errors.append(f"{module_file.name} 的必需 Oracle {oid} 未在注册表登记")
            for profile_file in sorted((CONFIG_DIR / "profiles").glob("*f4*.yaml")):
                profile_doc = read_yaml(profile_file)
                for oid in (profile_doc.get("oracle_policy", {}) or {}).get("required_ids", []) or []:
                    if str(oid) not in registered:
                        errors.append(f"{profile_file.name} 的必需 Oracle {oid} 未在注册表登记")
            for module_id, module_meta in (registry.get("modules", {}) or {}).items():
                ref = str((module_meta or {}).get("primary_spec") or "")
                if not ref:
                    warnings.append(f"模块 {module_id} 未登记 primary_spec")
                    continue
                spec_path = (registry_path.parent / ref).resolve()
                if not spec_path.exists():
                    warnings.append(f"模块 {module_id} 的需求规格不存在：{spec_path}")
        except Exception as exc:
            errors.append(f"Oracle 注册表校验失败：{exc}")

    if errors:
        print("[配置校验失败]")
        for item in errors:
            print(f"  - {item}")
        for item in warnings:
            print(f"[警告] {item}")
        return 1

    print("[配置校验通过]")
    print(f"  流程：{', '.join(FLOW_IDS)}")
    print(f"  门禁：{', '.join(GATE_IDS)}")
    print(f"  检查项：{len(all_check_ids)}")
    for path in module_paths:
        print(f"  模块配置：{path.name}")
    for item in warnings:
        print(f"[警告] {item}")
    return 0

def next_run_id(change_dir: Path, commit: str) -> str:
    """生成同目录下不重复的运行号。"""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    prefix = f"{stamp}-{commit[:7]}"
    seq = 1
    while (change_dir / f"{prefix}-{seq:02d}").exists():
        seq += 1
    return f"{prefix}-{seq:02d}"


def template_replace(text: str, values: dict[str, str]) -> str:
    """替换模板占位符。"""
    for key, value in values.items():
        text = text.replace(f"<{key}>", value)
    return text


def stage_template_name(flow_id: str) -> str:
    """返回流程对应的 Markdown 模板名。"""
    return {
        "F0": "f0-requirements-risk.md",
        "F1": "f1-plan-contract.md",
        "F2": "f2-implementation-selfcheck.md",
        "F3": "f3-independent-review.md",
        "F4": "f4-layered-verification.md",
    }[flow_id]


def make_stage_result(
    *,
    flow_id: str,
    gate_id: str,
    gate: dict[str, Any],
    run_id: str,
    change_id: str,
    module: str,
    commit: str,
    working_tree: dict[str, Any],
    environment_fingerprint: str,
    timestamp: str,
    module_oracle_ids: list[str] | None = None,
) -> dict[str, Any]:
    """从门禁配置生成待执行的阶段结果。

    F4 的 Oracle 是模块级配置：G4 只声明 VER-* 通用检查，传入 module_oracle_ids 时
    把本模块声明的 Oracle 补为待执行检查项；门禁里残留的其他模块 Oracle 一律剔除。
    """
    module_ids = [str(item) for item in (module_oracle_ids or [])]
    definitions: list[dict[str, Any]] = []
    for item in gate.get("checks", []):
        check_id = str(item["id"])
        if check_id.startswith("VER-"):
            definitions.append(item)
        elif module_ids and check_id in module_ids:
            definitions.append(item)
    if module_ids:
        existing = {str(item["id"]) for item in definitions}
        for oracle_id in module_ids:
            if oracle_id in existing:
                continue
            definitions.append(
                {
                    "id": oracle_id,
                    "title": f"业务 Oracle：{oracle_id}",
                    "required": True,
                    "severity": "blocking",
                    "source": "automated",
                }
            )
    checks = []
    for item in definitions:
        checks.append(
            {
                "id": item["id"],
                "title": item["title"],
                "status": "not_run",
                "severity": item["severity"],
                "required": bool(item["required"]),
                "source": item["source"],
                "executed_at": timestamp,
                "message": "待执行；不得将未执行视为通过",
                "evidence": [],
                "selected_attempt": None,
            }
        )
    summary = {
        "total": len(checks),
        "passed": 0,
        "failed": 0,
        "error": 0,
        "unconfirmed": 0,
        "not_run": len(checks),
        "skipped": 0,
    }
    return {
        "schema_version": "1.0",
        "run_id": run_id,
        "change_id": change_id,
        "flow_id": flow_id,
        "gate_id": gate_id,
        "module": module,
        "commit": commit,
        "working_tree": {
            "status": working_tree["status"],
            "diff_hash": working_tree.get("diff_hash"),
        },
        "environment_fingerprint": environment_fingerprint,
        "started_at": timestamp,
        "finished_at": timestamp,
        "outcome": "pending",
        "checks": checks,
        "evidence": [],
        "summary": summary,
        "decision": {
            "outcome": "pending",
            "reason": "待执行和人工确认",
            "decided_by": "待指定",
            "decided_at": timestamp,
            "expires_at": None,
            "exception_id": None,
        },
        "source_refs": [],
    }


def init_run(args: argparse.Namespace) -> int:
    """创建一次 F0-F4 运行目录、清单、阶段结果和索引。"""
    try:
        check_safe_id(args.change_id, "change_id")
        check_safe_id(args.module, "module")
        if args.risk_level not in RISK_LEVELS:
            raise ValueError(f"风险等级非法：{args.risk_level}")
        if args.working_tree not in {"clean", "dirty", "unknown"}:
            raise ValueError(f"工作树状态非法：{args.working_tree}")
    except ValueError as exc:
        print(f"[错误] {exc}")
        return 1

    module_path = CONFIG_DIR / "modules" / f"{args.module}.yaml"
    if not module_path.exists():
        print(f"[错误] 模块配置不存在：{module_path}")
        return 1

    pipeline = read_yaml(CONFIG_DIR / "pipeline.yaml")
    change_dir = RUNS_DIR / args.change_id
    run_id = args.run_id or next_run_id(change_dir, args.commit)
    check_safe_id(run_id, "run_id")
    run_dir = change_dir / run_id
    if run_dir.exists():
        print(f"[错误] 运行目录已存在，不会覆盖：{run_dir}")
        return 1

    timestamp = now_iso()
    stage_dirs: dict[str, Path] = {}
    for flow in pipeline["flows"]:
        stage_dir = run_dir / "stages" / flow["result_dir"]
        stage_dir.mkdir(parents=True, exist_ok=True)
        stage_dirs[flow["id"]] = stage_dir

    for name in ("git", "environment", "security", "ui", "api", "db", "files", "manual"):
        (run_dir / "evidence" / name).mkdir(parents=True, exist_ok=True)

    snapshot_dir = run_dir / "config-snapshot"
    (snapshot_dir / "gates").mkdir(parents=True, exist_ok=True)
    shutil.copy2(CONFIG_DIR / "pipeline.yaml", snapshot_dir / "pipeline.yaml")
    shutil.copy2(module_path, snapshot_dir / "module.yaml")
    shutil.copy2(CONFIG_DIR / "profiles" / "shadow-first.yaml", snapshot_dir / "shadow-first.yaml")
    for flow in pipeline["flows"]:
        source = resolve_config_ref(CONFIG_DIR, flow["config"])
        shutil.copy2(source, snapshot_dir / "gates" / source.name)

    module_doc = read_yaml(module_path)
    stage3_config = module_doc.get("stage3", {}) if isinstance(module_doc, dict) else {}
    stage3_profile_ref = stage3_config.get("profile") if isinstance(stage3_config, dict) else None
    if stage3_profile_ref:
        stage3_profile_source = resolve_config_ref(module_path.parent, str(stage3_profile_ref))
        if not stage3_profile_source.exists():
            print(f"[错误] 阶段3配置档不存在：{stage3_profile_source}")
            return 1
        shutil.copy2(stage3_profile_source, snapshot_dir / "stage3-profile.yaml")
    stage4_config = module_doc.get("stage4", {}) if isinstance(module_doc, dict) else {}
    stage4_profile_ref = stage4_config.get("profile") if isinstance(stage4_config, dict) else None
    if stage4_profile_ref:
        stage4_profile_source = resolve_config_ref(module_path.parent, str(stage4_profile_ref))
        if not stage4_profile_source.exists():
            print(f"[错误] 阶段4配置档不存在：{stage4_profile_source}")
            return 1
        shutil.copy2(stage4_profile_source, snapshot_dir / "stage4-profile.yaml")

    f4_required_oracles: list[str] = []
    f4_config = module_doc.get("f4", {}) if isinstance(module_doc, dict) else {}
    f4_profile_ref = f4_config.get("profile") if isinstance(f4_config, dict) else None
    f4_manifest_ref = f4_config.get("test_manifest") if isinstance(f4_config, dict) else None
    if f4_profile_ref:
        f4_profile_source = resolve_config_ref(module_path.parent, str(f4_profile_ref))
        if not f4_profile_source.exists():
            print(f"[错误] F4配置档不存在：{f4_profile_source}")
            return 1
        shutil.copy2(f4_profile_source, snapshot_dir / "f4-profile.yaml")
        f4_profile_doc = read_yaml(f4_profile_source)
        baseline_ref = str(((f4_profile_doc.get("preflight", {}) or {}).get("template_integrity", {}) or {}).get("baseline_file") or "")
        baseline_source = resolve_config_ref(f4_profile_source.parent, baseline_ref) if baseline_ref else None
        if baseline_source and baseline_source.exists():
            (snapshot_dir / "f4").mkdir(parents=True, exist_ok=True)
            shutil.copy2(baseline_source, snapshot_dir / "f4" / baseline_source.name)
        f4_required_oracles = [str(item) for item in ((f4_profile_doc.get("oracle_policy", {}) or {}).get("required_ids", []) or [])]
        oracle_ref = str((f4_profile_doc.get("oracle_policy", {}) or {}).get("source") or "")
        oracle_source = resolve_config_ref(f4_profile_source.parent, oracle_ref) if oracle_ref else None
        if oracle_source and oracle_source.exists():
            (snapshot_dir / "f4").mkdir(parents=True, exist_ok=True)
            shutil.copy2(oracle_source, snapshot_dir / "f4" / oracle_source.name)
    if f4_manifest_ref:
        f4_manifest_source = resolve_config_ref(module_path.parent, str(f4_manifest_ref))
        if not f4_manifest_source.exists():
            print(f"[错误] F4测试清单不存在：{f4_manifest_source}")
            return 1
        shutil.copy2(f4_manifest_source, snapshot_dir / "f4-test-manifest.json")

    config_digest = snapshot_hash(snapshot_dir)
    working_tree = {
        "status": args.working_tree,
        "diff_hash": args.diff_hash,
        "status_summary": args.working_tree_summary,
    }
    manifest = {
        "schema_version": "1.0",
        "run_id": run_id,
        "change_id": args.change_id,
        "title": args.title,
        "module": args.module,
        "risk_level": args.risk_level,
        "commit": args.commit,
        "base_commit": args.base_commit,
        "working_tree": working_tree,
        "environment": {
            "name": args.environment_name,
            "fingerprint": args.environment_fingerprint,
            "captured_at": timestamp,
            "services": {},
        },
        "config_snapshot": {
            "path": "config-snapshot",
            "sha256": config_digest,
        },
        "owners": {
            "author": args.author,
            "executor": args.executor,
            "reviewer": args.reviewer,
            "approver": args.approver,
        },
        "stages": [],
        "source_refs": [
            {
                "system": "qualityflow",
                "kind": "in-repo-governance-assets",
                "path": "config",
                "run_id": None,
                "usable_as_current_evidence": False,
                "note": "业务 Oracle、环境指纹、基线、责任人与历史 G2 证据均已并入 qualityflow；历史资产仅作参考，不自动作为当前运行证据",
            }
        ],
        "created_at": timestamp,
        "created_by": args.created_by,
    }

    values = {
        "change-id": args.change_id,
        "run-id": run_id,
        "title": args.title,
        "module": args.module,
        "risk-level": args.risk_level,
        "commit": args.commit,
        "fingerprint": args.environment_fingerprint,
        "timestamp": timestamp,
        "clean-or-dirty": args.working_tree,
        "flow-id": "F0",
        "gate-id": "G0",
        "outcome": "pending",
        "requirements-baseline": "stages/f0-requirements-risk/requirements-baseline.md",
    }

    for flow in pipeline["flows"]:
        flow_id = flow["id"]
        gate_id = flow["gate"]
        gate_path = snapshot_dir / "gates" / Path(flow["config"]).name
        gate = read_yaml(gate_path)
        stage_dir = stage_dirs[flow_id]
        if "raw" in gate.get("required_artifacts", []):
            (stage_dir / "raw").mkdir(parents=True, exist_ok=True)
        result = make_stage_result(
            flow_id=flow_id,
            gate_id=gate_id,
            gate=gate,
            run_id=run_id,
            change_id=args.change_id,
            module=args.module,
            commit=args.commit,
            working_tree=working_tree,
            environment_fingerprint=args.environment_fingerprint,
            timestamp=timestamp,
            module_oracle_ids=f4_required_oracles if flow_id == "F4" else None,
        )
        write_json(stage_dir / "result.json", result)
        stage_values = dict(values)
        stage_values.update({"flow-id": flow_id, "gate-id": gate_id})
        tmpl = TEMPLATE_DIR / "stages" / stage_template_name(flow_id)
        write_text(stage_dir / "result.md", template_replace(tmpl.read_text(encoding="utf-8"), stage_values))
        manifest["stages"].append(
            {
                "flow_id": flow_id,
                "gate_id": gate_id,
                "config_path": f"config-snapshot/gates/{gate_path.name}",
                "result_path": f"stages/{flow['result_dir']}/result.json",
            }
        )

    write_json(run_dir / "run-manifest.json", manifest)
    index_tmpl = (TEMPLATE_DIR / "change" / "index.md").read_text(encoding="utf-8")
    write_text(run_dir / "index.md", template_replace(index_tmpl, values))

    generate_indexes(ROOT)
    print(f"[已创建运行] {run_dir}")
    print(f"  run_id：{run_id}")
    print(f"  change_id：{args.change_id}")
    print(f"  模块：{args.module}")
    print(f"  配置快照哈希：{config_digest}")
    print("  下一步：完成 F0 文档，更新各阶段 result.json，再运行 validate-run")
    return 0

def enforce_condition(condition: bool, message: str, errors: list[str]) -> None:
    """在条件不满足时记录错误。"""
    if not condition:
        errors.append(message)


def validate_evidence_path(run_dir: Path, evidence: dict[str, Any], label: str, errors: list[str]) -> None:
    """校验证据路径存在。"""
    path_value = evidence.get("path")
    if not path_value:
        errors.append(f"{label} 的证据缺少 path")
        return
    path = Path(str(path_value))
    if not path.is_absolute():
        path = run_dir / path
    if not path.exists():
        errors.append(f"{label} 的证据不存在：{path}")


def validate_result_semantics(
    *,
    run_dir: Path,
    manifest: dict[str, Any],
    stage: dict[str, Any],
    result: dict[str, Any],
    gate: dict[str, Any],
) -> tuple[list[str], list[str]]:
    """校验单个阶段结果的必要语义。"""
    errors: list[str] = []
    warnings: list[str] = []
    label = f"{stage['flow_id']}/{stage['gate_id']}"

    for key in (
        "schema_version",
        "run_id",
        "change_id",
        "flow_id",
        "gate_id",
        "module",
        "commit",
        "working_tree",
        "environment_fingerprint",
        "started_at",
        "finished_at",
        "outcome",
        "checks",
        "evidence",
        "summary",
        "decision",
    ):
        enforce_condition(key in result, f"{label} 缺少字段 {key}", errors)
    if errors:
        return errors, warnings

    enforce_condition(result["schema_version"] == "1.0", f"{label} schema_version 必须为 1.0", errors)
    enforce_condition(result["run_id"] == manifest.get("run_id"), f"{label} run_id 与 manifest 不一致", errors)
    enforce_condition(result["change_id"] == manifest.get("change_id"), f"{label} change_id 与 manifest 不一致", errors)
    enforce_condition(result["flow_id"] == stage.get("flow_id"), f"{label} flow_id 与 manifest 不一致", errors)
    enforce_condition(result["gate_id"] == stage.get("gate_id"), f"{label} gate_id 与 manifest 不一致", errors)
    enforce_condition(result["module"] == manifest.get("module"), f"{label} module 与 manifest 不一致", errors)
    enforce_condition(result["commit"] == manifest.get("commit"), f"{label} commit 与 manifest 不一致", errors)
    enforce_condition(
        result["environment_fingerprint"] == manifest.get("environment", {}).get("fingerprint"),
        f"{label} 环境指纹与 manifest 不一致",
        errors,
    )
    enforce_condition(
        result.get("working_tree", {}).get("status") == manifest.get("working_tree", {}).get("status"),
        f"{label} 工作树状态与 manifest 不一致",
        errors,
    )
    enforce_condition(
        result.get("working_tree", {}).get("diff_hash") == manifest.get("working_tree", {}).get("diff_hash"),
        f"{label} 工作树差异哈希与 manifest 不一致",
        errors,
    )
    enforce_condition(result.get("outcome") in OUTCOMES, f"{label} outcome 非法：{result.get('outcome')}", errors)
    enforce_condition(
        result.get("decision", {}).get("outcome") == result.get("outcome"),
        f"{label} decision.outcome 与 outcome 不一致",
        errors,
    )

    checks = result.get("checks", [])
    if not isinstance(checks, list) or not checks:
        errors.append(f"{label} 没有检查项")
        checks = []

    expected_checks = {item.get("id"): item for item in gate.get("checks", [])}
    if stage.get("flow_id") == "F4":
        # F4 的 Oracle 属于模块级配置：按本次运行的 profile 展开期望检查项，
        # 并剔除全局门禁里其他模块的 Oracle，避免跨模块互相要求。
        profile_path = run_dir / "config-snapshot" / "f4-profile.yaml"
        if profile_path.exists():
            f4_policy = (read_yaml(profile_path).get("oracle_policy", {}) or {})
            module_required = {str(item) for item in (f4_policy.get("required_ids", []) or [])}
            module_optional = {str(item) for item in (f4_policy.get("optional_ids", []) or [])}
            # G4 只声明 VER-* 通用检查；非 VER 检查项必须由本模块 profile 声明，否则不参与期望集合。
            for foreign in list(expected_checks):
                if str(foreign).startswith("VER-"):
                    continue
                if foreign not in module_required and foreign not in module_optional:
                    expected_checks.pop(foreign, None)
            for oracle_id in module_required:
                expected_checks.setdefault(oracle_id, {"id": oracle_id, "required": True})
            # optional Oracle 未执行时不视为缺失，不纳入期望集合
    actual_checks: dict[str, dict[str, Any]] = {}
    summary_counts = {key: 0 for key in ("passed", "failed", "error", "unconfirmed", "not_run", "skipped")}
    for check in checks:
        check_id = check.get("id")
        if not CHECK_ID.fullmatch(str(check_id or "")):
            errors.append(f"{label} 检查 ID 非法：{check_id!r}")
        if check_id in actual_checks:
            errors.append(f"{label} 检查 ID 重复：{check_id}")
        actual_checks[check_id] = check
        status = check.get("status")
        if status not in CHECK_STATUSES:
            errors.append(f"{label}/{check_id} 状态非法：{status}")
        else:
            summary_counts[status] += 1
        if check.get("severity") not in {"blocking", "advisory", "info"}:
            errors.append(f"{label}/{check_id} severity 非法")
        if check.get("source") not in {"automated", "manual", "ai", "hybrid"}:
            errors.append(f"{label}/{check_id} source 非法")
        if status in {"passed", "failed", "unconfirmed"} and not check.get("evidence"):
            errors.append(f"{label}/{check_id} 状态为 {status} 但没有证据")
        for evidence in check.get("evidence", []):
            validate_evidence_path(run_dir, evidence, f"{label}/{check_id}", errors)
        if check_id not in expected_checks:
            warnings.append(f"{label} 存在门禁配置之外的检查：{check_id}")

    for expected_id in expected_checks:
        if expected_id not in actual_checks:
            errors.append(f"{label} 缺少门禁检查：{expected_id}")

    for evidence in result.get("evidence", []):
        validate_evidence_path(run_dir, evidence, f"{label}/stage", errors)

    summary = result.get("summary", {})
    enforce_condition(summary.get("total") == len(checks), f"{label} summary.total 与检查数不一致", errors)
    for status, count in summary_counts.items():
        enforce_condition(summary.get(status) == count, f"{label} summary.{status} 与检查结果不一致", errors)

    required_not_passed: dict[str, str] = {}
    for check_id, expected in expected_checks.items():
        actual = actual_checks.get(check_id)
        if actual and expected.get("required") and actual.get("status") != "passed":
            required_not_passed[check_id] = str(actual.get("status"))
    required_not_passed_labels = [f"{cid}:{status}" for cid, status in required_not_passed.items()]

    outcome = result.get("outcome")
    decision = result.get("decision", {})
    redlines = redline_ids(gate)
    redline_not_passed = sorted(
        cid for cid in redlines
        if actual_checks.get(cid, {}).get("status") != "passed"
    )
    if outcome in {"pass", "conditional_pass", "waive"} and redline_not_passed:
        errors.append(f"{label} 红线检查未通过，结论不得为 {outcome}：{', '.join(redline_not_passed)}")
    if outcome == "pass" and required_not_passed_labels:
        errors.append(f"{label} 结论为 pass，但必需检查未通过：{', '.join(required_not_passed_labels)}")
    if outcome in {"conditional_pass", "waive"}:
        enforce_condition(bool(decision.get("exception_id")), f"{label} {outcome} 必须引用 exception_id", errors)
        enforce_condition(bool(decision.get("expires_at")), f"{label} {outcome} 必须设置 expires_at", errors)
        scope = decision.get("exception_scope")
        if not isinstance(scope, list) or not [str(item).strip() for item in scope if str(item).strip()]:
            errors.append(f"{label} {outcome} 必须逐项填写 exception_scope")
        else:
            scope_ids = [str(item).strip() for item in scope if str(item).strip()]
            unknown = [item for item in scope_ids if item not in expected_checks]
            if unknown:
                errors.append(f"{label} exception_scope 引用了门禁之外的检查：{', '.join(unknown)}")
            hit = sorted(set(scope_ids) & redlines)
            if hit:
                errors.append(f"{label} exception_scope 覆盖红线检查：{', '.join(hit)}")
            uncovered = [cid for cid in required_not_passed if cid not in scope_ids]
            if uncovered:
                errors.append(
                    f"{label} 结论为 {outcome}，但以下必需检查未通过且不在例外范围：{', '.join(uncovered)}"
                )
            waived_errors = [cid for cid in scope_ids if required_not_passed.get(cid) == "error"]
            if waived_errors:
                errors.append(f"{label} error 状态不可豁免：{', '.join(waived_errors)}")
            noop = [cid for cid in scope_ids if cid not in required_not_passed]
            if noop:
                warnings.append(f"{label} exception_scope 中的检查本就通过或非必需：{', '.join(noop)}")
            exception = evaluate_exception(decision, redline=redlines)
            if not exception["usable"]:
                errors.append(f"{label} 例外不可用：{'；'.join(exception['reasons'])}")
    if outcome in {"pass", "conditional_pass", "waive"}:
        stage_dir = (run_dir / str(stage.get("result_path", ""))).parent
        for artifact in gate.get("required_artifacts", []):
            artifact_path = stage_dir / str(artifact).rstrip("/")
            if str(artifact).rstrip("/") == "raw":
                enforce_condition(
                    artifact_path.is_dir() and any(item.is_file() for item in artifact_path.rglob("*")),
                    f"{label} 结论为 {outcome}，但 raw 原始证据为空",
                    errors,
                )
            else:
                enforce_condition(
                    artifact_path.exists(),
                    f"{label} 结论为 {outcome}，但缺少必需产物：{artifact}",
                    errors,
                )
        enforce_condition(
            str(decision.get("decided_by", "")).strip() not in {"", "待指定"},
            f"{label} 结论为 {outcome}，但审批人未填写",
            errors,
        )

    if stage["flow_id"] == "F3" and outcome in {"pass", "conditional_pass", "waive"}:
        author = manifest.get("owners", {}).get("author")
        reviewer = manifest.get("owners", {}).get("reviewer")
        enforce_condition(author and reviewer and author != reviewer, f"{label} 评审人必须独立于实现作者", errors)
    if stage["flow_id"] == "F4" and outcome in {"pass", "conditional_pass", "waive"}:
        enforce_condition(bool(decision.get("decided_by")), f"{label} G4 {outcome} 必须有审批人", errors)
        try:
            from adapters.f4_layered_verification.result_writer import validate_f4_artifacts

            stage_dir = (run_dir / str(stage.get("result_path", ""))).parent
            # 必需 Oracle 以本次运行的模块 profile 为准（config-snapshot 已锁定）；
            # 仅当 profile 未声明且旧门禁仍带 oracles.required_ids 时回退，避免校验口径漂移。
            profile_path = run_dir / "config-snapshot" / "f4-profile.yaml"
            required_oracle_ids: list[str] = []
            if profile_path.exists():
                required_oracle_ids = [
                    str(item)
                    for item in ((read_yaml(profile_path).get("oracle_policy", {}) or {}).get("required_ids", []) or [])
                ]
            if not required_oracle_ids:
                required_oracle_ids = [
                    str(item) for item in (gate.get("oracles", {}) or {}).get("required_ids", []) or []
                ]
            errors.extend(
                validate_f4_artifacts(
                    run_dir=run_dir,
                    stage_dir=stage_dir,
                    manifest=manifest,
                    required_oracle_ids=required_oracle_ids,
                )
            )
        except Exception as exc:
            errors.append(f"{label} F4产物语义校验失败：{exc}")

    return errors, warnings


def validate_run(args: argparse.Namespace) -> int:
    """校验运行清单、阶段结果、证据路径和门禁语义。"""
    run_dir = Path(args.run_dir).resolve()
    manifest_path = run_dir / "run-manifest.json"
    if not manifest_path.exists():
        print(f"[错误] 运行清单不存在：{manifest_path}")
        return 1
    try:
        manifest = read_json(manifest_path)
    except Exception as exc:
        print(f"[错误] {exc}")
        return 1

    errors: list[str] = []
    warnings: list[str] = []
    for key in (
        "schema_version",
        "run_id",
        "change_id",
        "title",
        "module",
        "risk_level",
        "commit",
        "working_tree",
        "environment",
        "config_snapshot",
        "owners",
        "stages",
        "created_at",
        "created_by",
    ):
        enforce_condition(key in manifest, f"manifest 缺少字段 {key}", errors)
    if errors:
        for item in errors:
            print(f"[错误] {item}")
        return 1

    enforce_condition(manifest.get("schema_version") == "1.0", "manifest schema_version 必须为 1.0", errors)
    enforce_condition(manifest.get("risk_level") in RISK_LEVELS, "manifest 风险等级非法", errors)
    enforce_condition(
        manifest.get("working_tree", {}).get("status") in {"clean", "dirty", "unknown"},
        "manifest 工作树状态非法",
        errors,
    )
    enforce_condition(bool(manifest.get("commit")), "manifest 缺少提交号", errors)
    enforce_condition(len(manifest.get("stages", [])) == 5, "manifest 必须包含 5 个阶段", errors)

    stage_flow_ids = [item.get("flow_id") for item in manifest.get("stages", [])]
    enforce_condition(stage_flow_ids == FLOW_IDS, f"manifest 阶段顺序必须为 {FLOW_IDS}", errors)

    snapshot = run_dir / str(manifest.get("config_snapshot", {}).get("path", "config-snapshot"))
    if not snapshot.exists():
        errors.append(f"配置快照不存在：{snapshot}")
    else:
        actual_hash = snapshot_hash(snapshot)
        expected_hash = manifest.get("config_snapshot", {}).get("sha256")
        enforce_condition(actual_hash == expected_hash, "配置快照哈希与 manifest 不一致", errors)

    for stage in manifest.get("stages", []):
        result_path = run_dir / str(stage.get("result_path", ""))
        gate_path = run_dir / str(stage.get("config_path", ""))
        if not result_path.exists():
            errors.append(f"{stage.get('flow_id')} 结果不存在：{result_path}")
            continue
        if not gate_path.exists():
            errors.append(f"{stage.get('flow_id')} 门禁配置不存在：{gate_path}")
            continue
        try:
            result = read_json(result_path)
            gate = read_yaml(gate_path)
        except Exception as exc:
            errors.append(str(exc))
            continue
        stage_errors, stage_warnings = validate_result_semantics(
            run_dir=run_dir,
            manifest=manifest,
            stage=stage,
            result=result,
            gate=gate,
        )
        errors.extend(stage_errors)
        warnings.extend(stage_warnings)

    for source_ref in manifest.get("source_refs", []):
        # 兼容迁移前写入 systemquality 标记的历史 run；新 run 统一使用 qualityflow 标记。
        if source_ref.get("usable_as_current_evidence") is True:
            label = str(source_ref.get("system") or "外部资产")
            warnings.append(f"存在标记为当前证据的 {label} 历史结果，请确认提交和环境指纹一致")

    if errors:
        print("[运行校验失败]")
        for item in errors:
            print(f"  - {item}")
        for item in warnings:
            print(f"[警告] {item}")
        return 1

    print("[运行校验通过]")
    print(f"  运行目录：{run_dir}")
    print(f"  run_id：{manifest.get('run_id')}")
    for stage in manifest.get("stages", []):
        result = read_json(run_dir / stage["result_path"])
        print(
            f"  {stage['flow_id']}/{stage['gate_id']}：{result.get('outcome')} "
            f"({result.get('summary', {}).get('passed', 0)} passed / "
            f"{result.get('summary', {}).get('not_run', 0)} not_run)"
        )
    for item in warnings:
        print(f"[警告] {item}")
    return 0

def load_run_summary(run_dir: Path) -> dict[str, Any] | None:
    """读取一次运行并生成索引摘要。"""
    manifest_path = run_dir / "run-manifest.json"
    if not manifest_path.exists():
        return None
    try:
        manifest = read_json(manifest_path)
    except Exception:
        return None
    stages: list[dict[str, Any]] = []
    latest_stage = None
    latest_progress = None
    latest_outcome = "pending"
    updated_at = manifest.get("created_at")
    activity_keys = ("passed", "failed", "error", "unconfirmed", "skipped")
    for stage in manifest.get("stages", []):
        result_path = run_dir / str(stage.get("result_path", ""))
        outcome = "pending"
        finished_at = None
        progress = None
        activity = False
        if result_path.exists():
            try:
                result = read_json(result_path)
                outcome = result.get("outcome", "pending")
                finished_at = result.get("finished_at")
                summary = result.get("summary", {}) or {}
                total = int(summary.get("total", 0) or 0)
                passed = int(summary.get("passed", 0) or 0)
                executed = sum(int(summary.get(key, 0) or 0) for key in activity_keys)
                progress = f"{passed}/{total} passed" if total else None
                activity = outcome != "pending" or executed > 0
                if activity:
                    updated_at = finished_at or updated_at
            except Exception:
                outcome = "error"
                activity = True
        if activity:
            latest_stage = stage.get("flow_id")
            latest_progress = progress
            latest_outcome = outcome
        stages.append(
            {
                "flow_id": stage.get("flow_id"),
                "gate_id": stage.get("gate_id"),
                "outcome": outcome,
                "progress": progress,
                "result_path": str(Path(stage.get("result_path", "")).as_posix()),
                "finished_at": finished_at,
            }
        )
    return {
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "title": manifest.get("title"),
        "module": manifest.get("module"),
        "risk_level": manifest.get("risk_level"),
        "commit": manifest.get("commit"),
        "environment_fingerprint": manifest.get("environment", {}).get("fingerprint"),
        "working_tree": manifest.get("working_tree", {}).get("status"),
        "latest_stage": latest_stage,
        "latest_progress": latest_progress,
        "gate_status": latest_outcome,
        "started_at": manifest.get("created_at"),
        "updated_at": updated_at,
        "result_path": f"{manifest.get('change_id')}/{manifest.get('run_id')}/index.md",
        "stages": stages,
    }


def generate_indexes(root: Path) -> None:
    """扫描运行目录并生成运行级、变更级和全局索引。"""
    runs_dir = root / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    summaries: list[dict[str, Any]] = []
    for manifest_path in sorted(runs_dir.glob("*/*/run-manifest.json")):
        summary = load_run_summary(manifest_path.parent)
        if summary:
            summaries.append(summary)
        # run 级问题台账与索引同源生成，避免台账与 result.json 不一致。
        try:
            write_findings(manifest_path.parent)
        except Exception as exc:
            print(f"[警告] 问题台账生成失败：{manifest_path.parent}：{exc}", file=sys.stderr)
    summaries.sort(key=lambda item: (item.get("updated_at") or "", item.get("run_id") or ""), reverse=True)

    write_json(
        runs_dir / "index.json",
        {
            "schema_version": "1.0",
            "generated_at": now_iso(),
            "runs": summaries,
        },
    )

    lines = [
        "# 质量运行总索引",
        "",
        f"> 生成时间：{now_iso()}",
        "> 本文件由 `tools/qualityflow.py index` 生成，不手工维护。",
        "",
        "| 运行号 | 变更号 | 模块 | 风险 | 提交 | 工作树 | 当前阶段 | 门禁结论 | 更新时间 | 入口 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for item in summaries:
        entry = f"{item['change_id']}/{item['run_id']}/index.md"
        latest_stage_display = item.get("latest_stage") or "未开始"
        if item.get("latest_progress"):
            latest_stage_display = f"{latest_stage_display} ({item['latest_progress']})"
        lines.append(
            "| {run_id} | {change_id} | {module} | {risk_level} | {commit} | {working_tree} | "
            "{latest_stage_display} | {gate_status} | {updated_at} | [{entry}]({entry}) |".format(
                **item, entry=entry, latest_stage_display=latest_stage_display
            )
        )
    if not summaries:
        lines.append("| 暂无运行 |  |  |  |  |  |  |  |  |  |")
    write_text(runs_dir / "index.md", "\n".join(lines) + "\n")

    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in summaries:
        grouped.setdefault(str(item.get("change_id")), []).append(item)
    for change_id, items in grouped.items():
        change_dir = runs_dir / change_id
        change_dir.mkdir(parents=True, exist_ok=True)
        write_json(
            change_dir / "index.json",
            {
                "schema_version": "1.0",
                "generated_at": now_iso(),
                "change_id": change_id,
                "runs": items,
            },
        )
        change_lines = [
            f"# 变更运行索引：`{change_id}`",
            "",
            f"> 生成时间：{now_iso()}",
            "> 本文件由 `tools/qualityflow.py index` 生成，不手工维护。",
            "",
            "| 运行号 | 提交 | 环境 | 风险 | F0 | F1 | F2 | F3 | F4 | 当前结论 | 更新时间 |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for item in items:
            progress = item.get("latest_progress")
            current_stage = (item.get("latest_stage") or "未开始") + (f" ({progress})" if progress else "")

            stage_map = {
                stage["flow_id"]: (
                    f"{stage['outcome']} ({stage['progress']})"
                    if stage.get("progress")
                    else stage["outcome"]
                )
                for stage in item["stages"]
            }
            change_lines.append(
                "| {run_id} | {commit} | {environment_fingerprint} | {risk_level} | "
                "{F0} | {F1} | {F2} | {F3} | {F4} | {gate_status} | {updated_at} |".format(
                    **item,
                    F0=stage_map.get("F0", "pending"),
                    F1=stage_map.get("F1", "pending"),
                    F2=stage_map.get("F2", "pending"),
                    F3=stage_map.get("F3", "pending"),
                    F4=stage_map.get("F4", "pending"),
                )
            )
        write_text(change_dir / "index.md", "\n".join(change_lines) + "\n")

        for item in items:
            progress = item.get("latest_progress")
            current_stage = (item.get("latest_stage") or "未开始") + (f" ({progress})" if progress else "")

            run_dir = change_dir / item["run_id"]
            run_lines = [
                f"# 运行索引：`{item['run_id']}`",
                "",
                f"> 变更号：`{item['change_id']}`",
                f"> 模块：`{item['module']}`",
                f"> 提交号：`{item['commit']}`",
                f"> 环境指纹：`{item.get('environment_fingerprint')}`",
                f"> 风险等级：`{item['risk_level']}`",
                f"> 工作树：`{item.get('working_tree')}`",
                f"> 当前阶段：`{current_stage}`",
                f"> 当前结论：`{item['gate_status']}`",
                "",
                "| 流程 | 门禁 | 结论 | 检查进度 | 机器结果 |",
                "|---|---|---|---|---|",
            ]
            for stage in item["stages"]:
                run_lines.append(
                    f"| {stage['flow_id']} | {stage['gate_id']} | {stage['outcome']} | "
                    f"{stage.get('progress') or '—'} | `{stage['result_path']}` |"
                )
            run_lines.extend(
                [
                    "",
                    "## 查询入口",
                    "",
                    "- 运行清单：`run-manifest.json`",
                    "- 全流程问题台账：`findings.md`（机器版 `findings.json`）",
                    "- 原始证据：`evidence/`",
                    "- 配置快照：`config-snapshot/`",
                    "- 变更级索引：`../index.md`",
                    "- 全局索引：`../../index.md`",
                ]
            )
            write_text(run_dir / "index.md", "\n".join(run_lines) + "\n")
            write_json(
                run_dir / "index.json",
                {
                    "schema_version": "1.0",
                    "generated_at": now_iso(),
                    **item,
                },
            )


def index_command(args: argparse.Namespace) -> int:
    """生成运行索引。"""
    generate_indexes(ROOT)
    print(f"[索引已生成] {RUNS_DIR / 'index.md'}")
    print(f"[机器索引] {RUNS_DIR / 'index.json'}")
    return 0


def run_layers_command(args: argparse.Namespace) -> int:
    """按测试清单执行指定层级的 F4 用例。"""
    sys.path.insert(0, str(ROOT))
    try:
        from adapters.f4_layered_verification.layer_runner import run_layers
    except Exception as exc:
        print(f"[错误] 无法加载分层执行器：{exc}", file=sys.stderr)
        return 2
    code = int(run_layers(args))
    generate_indexes(ROOT)
    return code


def compose_f4_command(args: argparse.Namespace) -> int:
    """通用组装 F4 输入六件套。"""
    sys.path.insert(0, str(ROOT))
    try:
        from tools.compose_f4_inputs import compose, load_env_file
    except Exception as exc:
        print(f"[错误] 无法加载 compose 组装器：{exc}", file=sys.stderr)
        return 2
    try:
        environment = (
            load_env_file(Path(args.env_file))
            if getattr(args, "env_file", None)
            else None
        )
        summary = compose(
            Path(args.run_dir).resolve(),
            module_id=getattr(args, "module", None),
            refresh_environment=bool(getattr(args, "refresh_environment", False)),
            env=environment,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 组装失败：{exc}", file=sys.stderr)
        return 2
    print("[compose-f4] 输入已生成：")
    for key, value in summary.items():
        print(f"  {key}: {value}")
    return 0


def autogen_command(args: argparse.Namespace) -> int:
    """生成 F0/F1 阶段结果，或 F2/F3 的评审输入文件。"""
    sys.path.insert(0, str(ROOT))
    try:
        from adapters.autogen_stages import generate_stage
    except Exception as exc:
        print(f"[错误] 无法加载自动登记器：{exc}", file=sys.stderr)
        return 2
    try:
        output = generate_stage(Path(args.run_dir).resolve(), args.flow)
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 自动登记失败：{exc}", file=sys.stderr)
        return 2
    outcome = output.get("outcome")
    print(f"[autogen] {args.flow} 完成" + (f"，结论 {outcome}" if outcome else ""))
    return 0 if outcome in {None, "pass", "generated"} else 1


def run_all_command(args: argparse.Namespace) -> int:
    """一键编排 F0-F4。"""
    sys.path.insert(0, str(ROOT))
    try:
        from adapters.orchestrator import Orchestrator
    except Exception as exc:
        print(f"[错误] 无法加载编排器：{exc}", file=sys.stderr)
        return 2
    code = int(Orchestrator(args).run())
    return code


def run_stage3_command(args: argparse.Namespace) -> int:
    """调用阶段3运行器并在结束后刷新索引。"""
    sys.path.insert(0, str(ROOT))
    try:
        from adapters.f2_pr_selfcheck.runner import run_stage3
    except Exception as exc:
        print(f"[错误] 无法加载阶段3运行器：{exc}", file=sys.stderr)
        return 2
    code = int(run_stage3(args))
    generate_indexes(ROOT)
    return code


def run_stage4_command(args: argparse.Namespace) -> int:
    """调用阶段4运行器并在结束后刷新索引。"""
    sys.path.insert(0, str(ROOT))
    try:
        from adapters.f3_independent_review.runner import run_stage4
    except Exception as exc:
        print(f"[错误] 无法加载阶段4运行器：{exc}", file=sys.stderr)
        return 2
    code = int(run_stage4(args))
    generate_indexes(ROOT)
    return code


def run_f4_command(args: argparse.Namespace) -> int:
    """调用F4分层验证运行器并在结束后刷新索引。"""
    sys.path.insert(0, str(ROOT))
    try:
        from adapters.f4_layered_verification.runner import run_f4
    except Exception as exc:
        print(f"[错误] 无法加载F4运行器：{exc}", file=sys.stderr)
        return 2
    code = int(run_f4(args))
    generate_indexes(ROOT)
    return code


def run_l1_command(args: argparse.Namespace) -> int:
    """执行测试清单中的 L1 单元测试并落证据。"""
    sys.path.insert(0, str(ROOT))
    try:
        from adapters.f4_layered_verification.l1_runner import run_l1
    except Exception as exc:
        print(f"[错误] 无法加载 L1 执行器：{exc}", file=sys.stderr)
        return 2
    return int(run_l1(args))


def build_parser() -> argparse.ArgumentParser:
    """构建命令行参数。"""
    parser = argparse.ArgumentParser(description="qualityflow 前五流程工具")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_config_parser = subparsers.add_parser("validate-config", help="校验配置、Schema 和模板")
    validate_config_parser.set_defaults(func=validate_config)

    init_parser = subparsers.add_parser("init-run", help="创建一次 F0-F4 运行目录")
    init_parser.add_argument("--change-id", required=True)
    init_parser.add_argument("--title", required=True)
    init_parser.add_argument("--module", default="order-management")
    init_parser.add_argument("--risk-level", required=True, choices=sorted(RISK_LEVELS))
    init_parser.add_argument("--commit", required=True)
    init_parser.add_argument("--base-commit", default=None)
    init_parser.add_argument("--working-tree", required=True, choices=["clean", "dirty", "unknown"])
    init_parser.add_argument("--diff-hash", default=None)
    init_parser.add_argument("--working-tree-summary", default=None)
    init_parser.add_argument("--environment-name", default="local")
    init_parser.add_argument("--environment-fingerprint", required=True)
    init_parser.add_argument("--author", required=True)
    init_parser.add_argument("--executor", required=True)
    init_parser.add_argument("--reviewer", required=True)
    init_parser.add_argument("--approver", required=True)
    init_parser.add_argument("--created-by", required=True)
    init_parser.add_argument("--run-id", default=None)
    init_parser.set_defaults(func=init_run)

    validate_run_parser = subparsers.add_parser("validate-run", help="校验运行清单、阶段结果和证据")
    validate_run_parser.add_argument("run_dir")
    validate_run_parser.set_defaults(func=validate_run)

    stage3_parser = subparsers.add_parser("run-stage3", help="执行阶段3 PR提交前自审")
    stage3_parser.add_argument("--run-dir", required=True)
    stage3_parser.add_argument("--mode", choices=["local-diff", "pull-request"], default=None)
    stage3_parser.add_argument("--repo-root")
    stage3_parser.add_argument("--base-commit")
    stage3_parser.add_argument("--head-commit")
    stage3_parser.add_argument("--profile")
    stage3_parser.add_argument("--pr-url")
    stage3_parser.add_argument("--pr-metadata-file")
    stage3_parser.add_argument("--external-review-file")
    stage3_parser.add_argument("--external-review-provider", choices=["coderabbit", "cnb-codebuddy"])
    stage3_parser.add_argument("--self-review-file")
    stage3_parser.add_argument("--scan-full-semgrep", action="store_true")
    stage3_parser.add_argument("--validate-only", action="store_true")
    stage3_parser.set_defaults(func=run_stage3_command)

    stage4_parser = subparsers.add_parser("run-stage4", help="执行阶段4独立评审与本地CodeQL")
    stage4_parser.add_argument("--run-dir", required=True)
    stage4_parser.add_argument("--profile")
    stage4_parser.add_argument("--repo-root")
    stage4_parser.add_argument("--reviewer")
    stage4_parser.add_argument("--review-checklist-file")
    stage4_parser.add_argument("--review-decision-file")
    stage4_parser.add_argument("--codeql-preview", action="store_true")
    stage4_parser.add_argument("--validate-only", action="store_true")
    stage4_parser.set_defaults(func=run_stage4_command)

    f4_parser = subparsers.add_parser("run-f4", help="执行F4分层验证、Oracle和G4准出")
    f4_parser.add_argument("--run-dir", required=True)
    f4_parser.add_argument("--profile")
    f4_parser.add_argument("--test-manifest")
    f4_parser.add_argument("--oracle-source")
    f4_parser.add_argument("--repo-root")
    f4_parser.add_argument("--environment-file")
    f4_parser.add_argument("--account-matrix-file")
    f4_parser.add_argument("--layers-file")
    f4_parser.add_argument("--oracle-results-file")
    f4_parser.add_argument("--defects-file")
    f4_parser.add_argument("--manual-acceptance-file")
    f4_parser.add_argument("--preview", action="store_true")
    f4_parser.add_argument("--validate-only", action="store_true")
    f4_parser.set_defaults(func=run_f4_command)

    l1_parser = subparsers.add_parser("run-l1", help="执行测试清单中的L1单元测试并落证据")
    l1_parser.add_argument("--run-dir", required=True)
    l1_parser.add_argument("--test-manifest")
    l1_parser.add_argument("--timeout", type=int, default=900)
    l1_parser.set_defaults(func=run_l1_command)

    layers_parser = subparsers.add_parser("run-layers", help="按层级执行F4测试清单用例")
    layers_parser.add_argument("--run-dir", required=True)
    layers_parser.add_argument("--layer", default="all", help="L0,L1,...,L5 逗号分隔；all 表示全部")
    layers_parser.add_argument("--case", default="", help="仅执行指定 case_id，逗号分隔")
    layers_parser.add_argument("--test-manifest")
    layers_parser.add_argument("--timeout", type=int, default=1800)
    layers_parser.set_defaults(func=run_layers_command)

    compose_parser = subparsers.add_parser("compose-f4", help="通用组装F4输入文件")
    compose_parser.add_argument("--run-dir", required=True)
    compose_parser.add_argument("--module")
    compose_parser.add_argument("--refresh-environment", action="store_true")
    compose_parser.add_argument("--env-file", default=None, help="显式加载 .env 中的地址、只读库和账号变量")
    compose_parser.set_defaults(func=compose_f4_command)

    autogen_parser = subparsers.add_parser("autogen", help="自动登记F0/F1结果或生成F2/F3评审输入")
    autogen_parser.add_argument("--run-dir", required=True)
    autogen_parser.add_argument("--flow", required=True, choices=["F0", "F1", "F2", "F3"])
    autogen_parser.set_defaults(func=autogen_command)

    run_all_parser = subparsers.add_parser("run-all", help="一键编排F0-F4全流程")
    run_all_parser.add_argument("--change-id", required=True)
    run_all_parser.add_argument("--module", required=True)
    run_all_parser.add_argument("--risk-level", required=True, choices=sorted(RISK_LEVELS))
    run_all_parser.add_argument("--title", default="")
    run_all_parser.add_argument("--repo-root", default=str(ROOT.parent / "prop_new"))
    run_all_parser.add_argument("--runs-root", default=str(ROOT / "runs"))
    run_all_parser.add_argument("--run-dir", default=None)
    run_all_parser.add_argument("--commit", default=None)
    run_all_parser.add_argument("--base-commit", default=None)
    run_all_parser.add_argument("--environment-name", default="local")
    run_all_parser.add_argument("--mode", choices=["shadow", "formal"], default="shadow")
    run_all_parser.add_argument("--stage-mode", choices=["local-diff", "pull-request"], default="pull-request")
    run_all_parser.add_argument("--layers", default="all")
    run_all_parser.add_argument("--test-timeout", type=int, default=1800)
    run_all_parser.add_argument("--external-review-file", default=None)
    run_all_parser.add_argument("--external-review-provider", choices=["coderabbit", "cnb-codebuddy"], default=None)
    run_all_parser.add_argument("--refresh-environment", action="store_true")
    run_all_parser.add_argument("--env-file", default=None, help="显式加载 .env 中的地址、只读库和账号变量")
    run_all_parser.add_argument("--auto-manual", action="store_true")
    run_all_parser.add_argument(
        "--resume-from",
        default=None,
        choices=["preflight", "init-run", "F0", "F1", "F2", "F3", "F4-execute", "F4-compose", "F4-judge", "validate-run", "index"],
    )
    run_all_parser.add_argument("--dry-run", action="store_true")
    run_all_parser.set_defaults(func=run_all_command)


    index_parser = subparsers.add_parser("index", help="重新生成运行索引")
    index_parser.set_defaults(func=index_command)
    return parser


def main() -> int:
    """命令入口。"""
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"[未处理错误] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
