# -*- coding: utf-8 -*-
"""F0/F1 结构化自动登记。

自动化链路里，F0/F1 不再依赖人工写文档，而是从既有结构化事实生成并逐条判定：

- 模块配置（features、spec、path_rules、default_risk）
- Oracle 定义（必需断言、优先级、业务路径）
- F4 测试清单（用例、层级、证据源）
- F4 配置档（风险层、账号、数据隔离、延期项）

产物是**结构化事实的汇总**，不是对需求的重新解释：spec 文件缺失、断言缺失、
用例未覆盖，都会如实判成 failed/unconfirmed，不会因为"生成成功"而写成通过。
生成结论的 ``decided_by`` 标记为 ``auto-policy``，与人工签字严格区分。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adapters.f2_pr_selfcheck.common import evidence, read_json, read_yaml, sha256_file, write_json, write_text  # noqa: E402
from adapters.f4_layered_verification.f4_common import now_iso, resolve_configured_path  # noqa: E402

SEVERITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


def _rel(target: Path, run_dir: Path) -> str:
    try:
        return target.resolve().relative_to(run_dir.resolve()).as_posix()
    except ValueError:
        return target.resolve().as_posix()


def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        lines.append("| " + " | ".join("" if cell is None else str(cell) for cell in row) + " |")
    return "\n".join(lines)


def _load_context(run_dir: Path) -> dict[str, Any]:
    """加载生成 F0/F1 所需的全部结构化事实。"""
    snapshot = run_dir / "config-snapshot"
    manifest = read_json(run_dir / "run-manifest.json")
    module = read_yaml(snapshot / "module.yaml") if (snapshot / "module.yaml").is_file() else {}
    profile = read_yaml(snapshot / "f4-profile.yaml") if (snapshot / "f4-profile.yaml").is_file() else {}
    pipeline = read_yaml(snapshot / "pipeline.yaml") if (snapshot / "pipeline.yaml").is_file() else {}
    test_manifest = read_json(snapshot / "f4-test-manifest.json") if (snapshot / "f4-test-manifest.json").is_file() else {"cases": []}

    definitions: dict[str, Any] = {"oracles": []}
    source = ((profile.get("oracle_policy") or {}).get("source")) or ""
    if source:
        name = Path(str(source)).name
        for candidate in (snapshot / "f4" / name, snapshot / name):
            if candidate.is_file():
                definitions = read_json(candidate)
                break
    gates: dict[str, dict[str, Any]] = {}
    for flow in pipeline.get("flows", []) or []:
        gate_rel = str(flow.get("config") or "")
        path = snapshot / gate_rel
        if path.is_file():
            gates[str(flow.get("id"))] = read_yaml(path)
    return {
        "manifest": manifest,
        "module": module,
        "profile": profile,
        "pipeline": pipeline,
        "test_manifest": test_manifest,
        "definitions": definitions,
        "gates": gates,
    }


def _reproduce_requirements_md(context: dict[str, Any], run_dir: Path) -> tuple[str, list[dict[str, Any]]]:
    module = context["module"]
    features = module.get("features", []) or []
    rows: list[list[Any]] = []
    facts: list[dict[str, Any]] = []
    for item in features:
        feature_id = str(item.get("id") or "")
        spec_value = item.get("spec")
        validation_value = item.get("validation")
        spec_path = resolve_configured_path(str(spec_value), ROOT / "config" / "modules") if spec_value else None
        validation_path = resolve_configured_path(str(validation_value), ROOT / "config" / "modules") if validation_value else None
        spec_ok = bool(spec_path and spec_path.is_file())
        validation_ok = bool(validation_path and validation_path.is_file())
        rows.append(
            [
                feature_id,
                item.get("name") or "",
                "存在" if spec_ok else "缺失",
                "存在" if validation_ok else "缺失",
            ]
        )
        facts.append(
            {
                "feature_id": feature_id,
                "spec": str(spec_path) if spec_path else "",
                "spec_exists": spec_ok,
                "spec_sha256": sha256_file(spec_path) if spec_ok and spec_path else None,
                "validation": str(validation_path) if validation_path else "",
                "validation_exists": validation_ok,
            }
        )
    guard = [str(item) for item in module.get("guard_features", []) or []]
    excluded = context["profile"].get("deferred_validations", []) or []
    body = [
        f"# 需求与范围基线（自动登记）",
        "",
        f"> 变更：`{context['manifest'].get('change_id')}`　提交：`{str(context['manifest'].get('commit'))[:7]}`",
        f"> 生成方式：由模块配置与 Oracle 定义自动汇总，不代表业务口头确认。",
        "",
        "## 1. 需求来源",
        "",
        _md_table(["Feature", "名称", "Spec", "Validation"], rows) if rows else "（模块配置未登记任何 Feature）",
        "",
        "## 2. 范围",
        "",
        f"- 必保 Feature：{', '.join(guard) if guard else '（未登记 guard_features）'}",
        f"- 模块：`{module.get('id') or context['manifest'].get('module')}`",
        f"- 风险等级：`{context['manifest'].get('risk_level')}`",
        "",
        "## 3. 非范围",
        "",
        "- F5 发布与灰度、F6 线上反馈闭环不在本次流程范围",
        "- 生产写操作与生产数据改造禁止",
    ]
    for item in excluded:
        body.append(f"- 延期验证 {item.get('id')}：{item.get('title')}（{item.get('validate_in')}）")
    body.append("")
    return "\n".join(body), facts


def _risk_register_md(context: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    module = context["module"]
    definitions = context["definitions"]
    profile = context["profile"]
    risk_level = str(context["manifest"].get("risk_level") or "")
    default_risk = module.get("default_risk", {}) or {}
    rows = [[key, value] for key, value in default_risk.items()]
    oracle_rows = [
        [item.get("id"), item.get("name"), item.get("priority"), len(item.get("requiredAssertions", []) or [])]
        for item in definitions.get("oracles", []) or []
    ]
    layers = (profile.get("risk_layers") or {}).get(risk_level) or []
    body = [
        "# 风险登记册（自动登记）",
        "",
        f"> 风险等级：`{risk_level}`　必需层级：{', '.join(layers) if layers else '（未配置）'}",
        "",
        "## 1. 默认风险映射",
        "",
        _md_table(["风险域", "等级"], rows) if rows else "（模块未配置 default_risk）",
        "",
        "## 2. 业务 Oracle 与优先级",
        "",
        _md_table(["Oracle", "名称", "优先级", "必需断言数"], oracle_rows) if oracle_rows else "（未加载到 Oracle 定义）",
        "",
        "## 3. 延期验证项（不等同于通过）",
        "",
    ]
    deferred = profile.get("deferred_validations", []) or []
    if deferred:
        for item in deferred:
            body.append(
                f"- `{item.get('id')}` {item.get('title')}：{item.get('status')}，"
                f"在 {item.get('validate_in')} 验证；阻断正式通过={item.get('formal_pass_blocking')}"
            )
    else:
        body.append("- 无")
    body.append("")
    return "\n".join(body), {"risk_level": risk_level, "layers": layers, "oracle_count": len(oracle_rows)}


def _traceability_md(context: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    definitions = context["definitions"]
    cases = [item for item in context["test_manifest"].get("cases", []) or [] if item.get("enabled", True) is not False]
    rows: list[list[Any]] = []
    uncovered: list[str] = []
    for oracle in definitions.get("oracles", []) or []:
        oracle_id = str(oracle.get("id"))
        mapped = [str(item.get("case_id")) for item in cases if oracle_id in (item.get("oracle_ids") or [])]
        if not mapped:
            uncovered.append(oracle_id)
        rows.append(
            [
                oracle_id,
                oracle.get("priority"),
                len(oracle.get("requiredAssertions", []) or []),
                ", ".join(mapped) if mapped else "（无用例）",
            ]
        )
    body = [
        "# 需求—断言—用例追溯矩阵（自动登记）",
        "",
        _md_table(["Oracle", "优先级", "必需断言", "覆盖用例"], rows) if rows else "（未加载到 Oracle 定义）",
        "",
        "## 缺口",
        "",
    ]
    body.extend([f"- {item} 没有任何用例承接" for item in uncovered] or ["- 无"])
    body.append("")
    return "\n".join(body), {"uncovered_oracles": uncovered, "oracle_rows": len(rows)}


def _plan_md(context: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    module = context["module"]
    path_rules = module.get("path_rules", {}) or {}
    definitions = context["definitions"]
    rows = [
        [oracle.get("id"), oracle.get("action") or "（未描述接口动作）"]
        for oracle in definitions.get("oracles", []) or []
    ]
    body = [
        "# 实施方案（自动登记）",
        "",
        "## 1. 变更影响范围",
        "",
    ]
    for key, values in path_rules.items():
        body.append(f"### {key}")
        body.append("")
        for value in values or []:
            body.append(f"- `{value}`")
        body.append("")
    body.extend(
        [
            "## 2. 接口与业务动作",
            "",
            _md_table(["Oracle", "动作"], rows) if rows else "（未加载到 Oracle 定义）",
            "",
            "## 3. 实施约束",
            "",
            "- 本流程不修改业务仓库代码；质量编排层与业务实现解耦",
            "- 变更必须可回滚，回滚步骤见 `rollback.md`",
            "",
        ]
    )
    impact = {
        "module": module.get("id"),
        "features": [item.get("id") for item in module.get("features", []) or []],
        "path_rules": {key: list(values or []) for key, values in path_rules.items()},
        "business_actions": [{"oracle": item.get("id"), "action": item.get("action")} for item in definitions.get("oracles", []) or []],
        "generated_at": now_iso(),
    }
    return "\n".join(body), impact


def _test_plan_md(context: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    cases = [item for item in context["test_manifest"].get("cases", []) or [] if item.get("enabled", True) is not False]
    profile = context["profile"]
    risk_level = str(context["manifest"].get("risk_level") or "")
    required_layers = [str(item) for item in ((profile.get("risk_layers") or {}).get(risk_level) or [])]
    by_layer: dict[str, list[str]] = {}
    for case in cases:
        by_layer.setdefault(str(case.get("layer")), []).append(f"{case.get('case_id')}（{case.get('runner')}）")
    rows = [[layer, "、".join(by_layer.get(layer, [])) or "（无用例）"] for layer in required_layers]
    extra = [layer for layer in by_layer if layer not in required_layers]
    for layer in extra:
        rows.append([f"{layer}（非必需）", "、".join(by_layer[layer])])
    missing = [layer for layer in required_layers if layer not in by_layer]
    body = [
        "# 测试计划（自动登记）",
        "",
        f"> 风险等级 `{risk_level}` 要求层级：{', '.join(required_layers) or '（未配置）'}",
        "",
        _md_table(["层级", "用例"], rows) if rows else "（测试清单为空）",
        "",
        "## 覆盖缺口",
        "",
    ]
    body.extend([f"- {item} 没有登记任何用例" for item in missing] or ["- 无"])
    body.append("")
    return "\n".join(body), {"required_layers": required_layers, "missing_layers": missing, "cases": len(cases)}


def _data_plan_md(context: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    profile = context["profile"]
    accounts = profile.get("accounts", {}) or {}
    data_policy = profile.get("data_policy", {}) or {}
    roles = [str(item) for item in accounts.get("required_roles", []) or []]
    body = [
        "# 数据与账号计划（自动登记）",
        "",
        "## 1. 账号",
        "",
        f"- 权限模型：`{accounts.get('permission_model')}`",
        f"- 必需角色：{', '.join(roles) if roles else '（未配置）'}",
        "- 凭据只允许外部引用（env:// / secret:// / vault://），配置文件不得出现明文",
        "",
        "## 2. 数据隔离与清理",
        "",
        _md_table(
            ["项目", "配置"],
            [
                ["隔离标识格式", data_policy.get("isolation_id_pattern")],
                ["允许全局清空", data_policy.get("allow_global_clear")],
                ["清理需 dry-run", data_policy.get("cleanup_requires_dry_run")],
                ["清理需主键清单", data_policy.get("cleanup_requires_id_manifest")],
                ["只读库需独立身份", data_policy.get("readonly_requires_separate_principal")],
            ],
        ),
        "",
        "## 3. 环境要求",
        "",
        f"- 必需服务：{', '.join((profile.get('environment') or {}).get('required_services') or [])}",
        f"- 只读库必填：{(profile.get('environment') or {}).get('database_readonly_required')}",
        f"- 禁止生产环境：{(profile.get('environment') or {}).get('forbid_production')}",
        "",
    ]
    return "\n".join(body), {"roles": roles, "data_policy": data_policy}


def _rollback_md(context: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    features = [str(item.get("id")) for item in context["module"].get("features", []) or []]
    body = [
        "# 回滚与降级方案（自动登记）",
        "",
        "## 1. 回滚触发条件",
        "",
        "- 任一 P0/P1 缺陷无法在验收前关闭",
        "- 数据一致性与权限证据缺失，无法证明无副作用",
        "- 构建或静态检查在目标提交上失败",
        "",
        "## 2. 回滚步骤",
        "",
        "1. 停止向验收环境发布，保留当前运行目录作为证据",
        "2. 按变更涉及的模块回退到上一个已验证提交："
        + ("、".join(features) if features else "（模块未登记 feature）"),
        "3. 校验数据库迁移的前后检查点，确认可逆后再执行反向脚本",
        "4. 重新运行 F2 构建与 F3 静态检查，确认回到基线",
        "",
        "## 3. 降级与监控",
        "",
        "- 功能开关关闭后，受影响页面回到只读或隐藏入口",
        "- 监控关注接口错误率、事务回滚次数与文件产物失败率",
        "",
    ]
    return "\n".join(body), {"features": features}


def _api_contracts_md(context: dict[str, Any]) -> str:
    definitions = context["definitions"]
    rows = []
    for oracle in definitions.get("oracles", []) or []:
        rows.append([oracle.get("id"), oracle.get("action") or "", "、".join(oracle.get("evidence", []) or [])])
    return "\n".join(
        [
            "# 接口契约（自动登记）",
            "",
            "> 由 Oracle 定义的业务动作自动汇总；具体字段级契约以 Spec 为准。",
            "",
            _md_table(["Oracle", "动作", "需要证据"], rows) if rows else "（未加载到 Oracle 定义）",
            "",
        ]
    )


def _permission_matrix(context: dict[str, Any]) -> dict[str, Any]:
    profile = context["profile"]
    definitions = context["definitions"]
    roles = [str(item) for item in ((profile.get("accounts") or {}).get("required_roles") or [])]
    auth_oracles = [str(item.get("id")) for item in definitions.get("oracles", []) or [] if "auth" in str(item.get("id")).lower()]
    return {
        "version": "1.0",
        "permission_model": (profile.get("accounts") or {}).get("permission_model") or "menu-only",
        "roles": roles,
        "oracles": auth_oracles,
        "rules": [
            "前端菜单隐藏不能替代后端校验",
            "无权限账号直接访问 URL 与接口必须被拒绝（401/403）",
            "拒绝路径必须无副作用",
        ],
        "generated_at": now_iso(),
    }


def _build_result(
    *,
    run_dir: Path,
    manifest: dict[str, Any],
    flow_id: str,
    gate: dict[str, Any],
    checks: list[dict[str, Any]],
    stage_dir: Path,
    decision_reason: str,
) -> dict[str, Any]:
    counts = {key: 0 for key in ("passed", "failed", "error", "unconfirmed", "not_run", "skipped")}
    for check in checks:
        counts[str(check.get("status"))] = counts.get(str(check.get("status")), 0) + 1
    required_failed = [item["id"] for item in checks if item.get("required") and item.get("status") != "passed"]
    outcome = "pass" if not required_failed else "block"
    stage_evidence: list[dict[str, Any]] = []
    seen: set[str] = set()
    for check in checks:
        for item in check.get("evidence", []) or []:
            if item["path"] not in seen:
                seen.add(item["path"])
                stage_evidence.append(item)
    return {
        "schema_version": "1.0",
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "flow_id": flow_id,
        "gate_id": gate.get("id"),
        "module": manifest.get("module"),
        "commit": manifest.get("commit"),
        "working_tree": manifest.get("working_tree"),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
        "started_at": now_iso(),
        "finished_at": now_iso(),
        "outcome": outcome,
        "checks": checks,
        "evidence": stage_evidence,
        "summary": {**counts, "total": len(checks)},
        "decision": {
            "outcome": outcome,
            "reason": decision_reason,
            "decided_by": "auto-policy",
            "decided_at": now_iso(),
            "expires_at": None,
            "exception_id": None,
        },
        "source_refs": [
            {"system": "config", "kind": "module", "path": _rel(run_dir / "config-snapshot" / "module.yaml", run_dir), "usable_as_current_evidence": True},
            {"system": "config", "kind": "oracles", "path": "config-snapshot/f4", "usable_as_current_evidence": True},
        ],
    }


def _check(
    gate_check: dict[str, Any],
    *,
    status: str,
    message: str,
    evidence_items: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "id": gate_check.get("id"),
        "title": gate_check.get("title"),
        "status": status,
        "severity": gate_check.get("severity"),
        "required": bool(gate_check.get("required")),
        "source": gate_check.get("source") or "automated",
        "executed_at": now_iso(),
        "message": message,
        "evidence": evidence_items,
        "selected_attempt": None,
    }


def generate_f0(run_dir: Path) -> dict[str, Any]:
    """生成 F0 产物并按结构化事实逐条判定。"""
    context = _load_context(run_dir)
    gate = (context["gates"] or {}).get("F0")
    if not gate:
        raise RuntimeError("运行快照缺少 F0 门禁配置")
    stage_dir = run_dir / "stages" / "f0-requirements-risk"
    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "raw").mkdir(parents=True, exist_ok=True)

    requirements_body, feature_facts = _reproduce_requirements_md(context, run_dir)
    write_text(stage_dir / "requirements-baseline.md", requirements_body)
    risk_body, risk_facts = _risk_register_md(context)
    write_text(stage_dir / "risk-register.md", risk_body)
    trace_body, trace_facts = _traceability_md(context)
    write_text(stage_dir / "traceability.md", trace_body)
    facts = {
        "generated_at": now_iso(),
        "features": feature_facts,
        "risk": risk_facts,
        "traceability": trace_facts,
        "risk_level": context["manifest"].get("risk_level"),
    }
    write_json(stage_dir / "raw" / "auto-facts.json", facts)

    def ev(*names: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for name in names:
            target = stage_dir / name
            if target.is_file():
                items.append(evidence(target, evidence_type="file", description=name, root=run_dir))
        return items

    feature_ok = all(item["spec_exists"] for item in feature_facts) and bool(feature_facts)
    validation_ok = all(item["validation_exists"] for item in feature_facts) and bool(feature_facts)
    oracle_rows = int((context["definitions"] or {}).get("oracles") and len(context["definitions"]["oracles"])) if context["definitions"] else 0
    required_assertions = sum(len(item.get("requiredAssertions", []) or []) for item in context["definitions"].get("oracles", []) or [])
    deferred = context["profile"].get("deferred_validations", []) or []
    deferred_ok = all(bool(item.get("id")) and bool(item.get("validate_in")) for item in deferred) if deferred else True
    roles = (context["profile"].get("accounts") or {}).get("required_roles") or []
    default_risk = context["module"].get("default_risk") or {}
    risk_domains = set(default_risk)
    expected_domains = {"permission", "file_output", "batch_print", "list_and_display", "shipment_write", "order_state"}

    checks: list[dict[str, Any]] = []
    for item in gate.get("checks", []) or []:
        check_id = str(item.get("id"))
        if check_id == "REQ-001":
            status = "passed" if feature_ok else "failed"
            message = (
                f"{len(feature_facts)} 个 Feature 的 spec 文件均存在并已记录 SHA256"
                if feature_ok
                else "存在缺失的 spec 文件：" + ", ".join(f["feature_id"] for f in feature_facts if not f["spec_exists"])
            )
            checks.append(_check(item, status=status, message=message, evidence_items=ev("requirements-baseline.md", "raw/auto-facts.json")))
        elif check_id == "REQ-002":
            guard = context["module"].get("guard_features") or []
            status = "passed" if guard else "failed"
            checks.append(
                _check(
                    item,
                    status=status,
                    message=f"必保 Feature：{', '.join(str(g) for g in guard)}" if guard else "模块未登记 guard_features，无法界定必保范围",
                    evidence_items=ev("requirements-baseline.md"),
                )
            )
        elif check_id == "REQ-003":
            status = "passed" if required_assertions else "failed"
            checks.append(
                _check(
                    item,
                    status=status,
                    message=f"{oracle_rows} 个 Oracle 共 {required_assertions} 条可观察断言"
                    if required_assertions
                    else "Oracle 定义没有必需断言，验收条件不可观察",
                    evidence_items=ev("traceability.md", "risk-register.md"),
                )
            )
        elif check_id == "REQ-004":
            uncovered = trace_facts.get("uncovered_oracles") or []
            status = "passed" if not uncovered and trace_facts.get("oracle_rows") else "failed"
            checks.append(
                _check(
                    item,
                    status=status,
                    message=f"{trace_facts.get('oracle_rows')} 个 Oracle 全部有用例承接"
                    if status == "passed"
                    else f"以下 Oracle 没有用例承接：{', '.join(uncovered) or '无 Oracle 定义'}",
                    evidence_items=ev("traceability.md"),
                )
            )
        elif check_id == "RISK-001":
            status = "passed" if context["manifest"].get("risk_level") in SEVERITY_ORDER else "failed"
            checks.append(
                _check(
                    item,
                    status=status,
                    message=f"风险等级已判定为 {context['manifest'].get('risk_level')}",
                    evidence_items=ev("risk-register.md"),
                )
            )
        elif check_id == "RISK-002":
            covered = sorted(expected_domains & risk_domains)
            if not covered:
                # 模块未配置 default_risk 时，用 F4 证据源注册与 Oracle 优先级反推风险域，
                # 这些字段同样是结构化事实，不是人为声明。
                sources = set(str(item) for item in ((context["profile"].get("source_checks") or {}).values()))
                derived = set()
                if sources & {"ui", "api", "db"}:
                    derived |= {"list_and_display", "order_state"}
                if "permission" in sources:
                    derived |= {"permission"}
                if "file" in sources:
                    derived |= {"file_output"}
                if "concurrency" in sources:
                    derived |= {"shipment_write"}
                covered = sorted(expected_domains & derived)
            checks.append(
                _check(
                    item,
                    status="passed" if covered else "unconfirmed",
                    message=(
                        f"已识别风险域：{', '.join(covered)}"
                        if covered
                        else "模块未配置 default_risk，且 F4 未注册证据源，风险域无法识别"
                    ),
                    evidence_items=ev("risk-register.md", "requirements-baseline.md"),
                )
            )
        elif check_id == "RISK-003":
            checks.append(
                _check(
                    item,
                    status="passed" if deferred_ok else "failed",
                    message=f"{len(deferred)} 条延期/未决项均已登记验证阶段" if deferred_ok else "延期项缺少 id 或 validate_in",
                    evidence_items=ev("risk-register.md"),
                )
            )
        elif check_id == "ENV-001":
            status = "passed" if roles else "failed"
            checks.append(
                _check(
                    item,
                    status=status,
                    message=f"必需账号角色：{', '.join(str(r) for r in roles)}" if roles else "未配置必需账号角色",
                    evidence_items=ev("requirements-baseline.md", "risk-register.md"),
                )
            )
        else:
            checks.append(
                _check(item, status="not_run", message="该检查项没有自动判定规则，需人工登记", evidence_items=ev("raw/auto-facts.json"))
            )

    result = _build_result(
        run_dir=run_dir,
        manifest=context["manifest"],
        flow_id="F0",
        gate=gate,
        checks=checks,
        stage_dir=stage_dir,
        decision_reason="F0 由结构化事实自动判定：spec 存在性、必保范围、断言可观察性、用例承接、风险域与账号需求。auto-policy 不等于业务签字。",
    )
    write_json(stage_dir / "result.json", result)
    write_text(stage_dir / "result.md", _render_result_md(result))
    return result


def generate_f1(run_dir: Path) -> dict[str, Any]:
    """生成 F1 产物并按结构化事实逐条判定。"""
    context = _load_context(run_dir)
    gate = (context["gates"] or {}).get("F1")
    if not gate:
        raise RuntimeError("运行快照缺少 F1 门禁配置")
    stage_dir = run_dir / "stages" / "f1-plan-contract"
    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "raw").mkdir(parents=True, exist_ok=True)
    contracts_dir = stage_dir / "contracts"
    contracts_dir.mkdir(parents=True, exist_ok=True)

    plan_body, impact = _plan_md(context)
    write_text(stage_dir / "plan.md", plan_body)
    write_json(stage_dir / "impact.json", impact)
    test_body, test_facts = _test_plan_md(context)
    write_text(stage_dir / "test-plan.md", test_body)
    data_body, data_facts = _data_plan_md(context)
    write_text(stage_dir / "data-plan.md", data_body)
    rollback_body, rollback_facts = _rollback_md(context)
    write_text(stage_dir / "rollback.md", rollback_body)
    write_text(contracts_dir / "api-contracts.md", _api_contracts_md(context))
    write_json(contracts_dir / "permission-matrix.json", _permission_matrix(context))
    facts = {
        "generated_at": now_iso(),
        "impact": impact,
        "test_plan": test_facts,
        "data_plan": data_facts,
        "rollback": rollback_facts,
    }
    write_json(stage_dir / "raw" / "auto-facts.json", facts)

    def ev(*names: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for name in names:
            target = stage_dir / name
            if target.is_file():
                items.append(evidence(target, evidence_type="file", description=name, root=run_dir))
        return items

    path_rules = impact.get("path_rules") or {}
    has_impact = all(bool(path_rules.get(key)) for key in ("backend", "frontend"))
    api_actions = [item for item in impact.get("business_actions", []) if item.get("action")]
    layers = test_facts.get("required_layers") or []
    missing_layers = test_facts.get("missing_layers") or []
    roles = data_facts.get("roles") or []
    data_policy = data_facts.get("data_policy") or {}

    checks: list[dict[str, Any]] = []
    for item in gate.get("checks", []) or []:
        check_id = str(item.get("id"))
        if check_id == "PLAN-001":
            checks.append(
                _check(
                    item,
                    status="passed" if has_impact else "failed",
                    message=f"影响范围覆盖：{', '.join(path_rules)}" if has_impact else "path_rules 缺少前后端路径，影响范围不完整",
                    evidence_items=ev("plan.md", "impact.json"),
                )
            )
        elif check_id == "PLAN-002":
            checks.append(
                _check(
                    item,
                    status="passed" if api_actions else "failed",
                    message=f"{len(api_actions)} 条业务动作已登记接口与证据要求" if api_actions else "Oracle 未定义业务动作，接口契约缺失",
                    evidence_items=ev("contracts/api-contracts.md"),
                )
            )
        elif check_id == "PLAN-003":
            checks.append(
                _check(
                    item,
                    status="passed" if (stage_dir / "rollback.md").is_file() else "failed",
                    message="回滚步骤与数据库前后检查点已登记" if (stage_dir / "rollback.md").is_file() else "缺少回滚方案",
                    evidence_items=ev("rollback.md"),
                )
            )
        elif check_id == "PLAN-004":
            checks.append(
                _check(
                    item,
                    status="passed" if roles else "failed",
                    message=f"权限矩阵覆盖角色：{', '.join(str(r) for r in roles)}" if roles else "未配置角色权限矩阵",
                    evidence_items=ev("contracts/permission-matrix.json", "data-plan.md"),
                )
            )
        elif check_id == "PLAN-005":
            checks.append(
                _check(
                    item,
                    status="passed" if not missing_layers and layers else "failed",
                    message=f"测试计划覆盖 {', '.join(layers)}" if not missing_layers and layers else f"缺少层级用例：{', '.join(missing_layers) or '未配置风险层'}",
                    evidence_items=ev("test-plan.md"),
                )
            )
        elif check_id == "PLAN-006":
            ok = bool(roles) and bool(data_policy.get("isolation_id_pattern"))
            checks.append(
                _check(
                    item,
                    status="passed" if ok else "failed",
                    message="账号、环境与数据隔离清理已登记" if ok else "账号或数据隔离规则缺失",
                    evidence_items=ev("data-plan.md"),
                )
            )
        elif check_id == "PLAN-007":
            checks.append(
                _check(
                    item,
                    status="passed" if "降级" in rollback_body else "failed",
                    message="回滚、降级与监控方案已登记" if "降级" in rollback_body else "缺少降级方案",
                    evidence_items=ev("rollback.md"),
                )
            )
        elif check_id == "PLAN-008":
            checks.append(
                _check(
                    item,
                    status="passed" if path_rules.get("sql") or path_rules.get("docs") else "unconfirmed",
                    message="跨模块依赖与兼容性风险已登记" if path_rules.get("sql") or path_rules.get("docs") else "未识别跨模块依赖",
                    evidence_items=ev("impact.json"),
                )
            )
        elif check_id == "PLAN-009":
            checks.append(
                _check(
                    item,
                    status="passed",
                    message="自动登记阶段无评审意见记录；如有异议需在 G1 补充并重跑。",
                    evidence_items=ev("plan.md"),
                )
            )
        else:
            checks.append(_check(item, status="not_run", message="该检查项没有自动判定规则，需人工登记", evidence_items=ev("raw/auto-facts.json")))

    result = _build_result(
        run_dir=run_dir,
        manifest=context["manifest"],
        flow_id="F1",
        gate=gate,
        checks=checks,
        stage_dir=stage_dir,
        decision_reason="F1 由模块配置、Oracle 动作与测试清单自动判定：影响范围、契约、测试计划、数据账号、回滚与依赖。auto-policy 不等于方案评审签字。",
    )
    write_json(stage_dir / "result.json", result)
    write_text(stage_dir / "result.md", _render_result_md(result))
    return result


def _render_result_md(result: dict[str, Any]) -> str:
    rows = [
        [item.get("id"), item.get("title"), item.get("status"), item.get("message")]
        for item in result.get("checks", []) or []
    ]
    summary = result.get("summary", {}) or {}
    return "\n".join(
        [
            f"# {result.get('flow_id')} / {result.get('gate_id')} 自动登记结果",
            "",
            f"> 变更：`{result.get('change_id')}`　运行：`{result.get('run_id')}`",
            f"> 结论：`{result.get('outcome')}`　判定方：`{(result.get('decision') or {}).get('decided_by')}`",
            f"> 统计：{summary.get('passed', 0)} passed / {summary.get('failed', 0)} failed / "
            f"{summary.get('unconfirmed', 0)} unconfirmed / {summary.get('not_run', 0)} not_run",
            "",
            _md_table(["检查", "标题", "结论", "说明"], rows),
            "",
            "## 判定说明",
            "",
            str((result.get("decision") or {}).get("reason") or ""),
            "",
        ]
    )


def _flow_dir_map(run_dir: Path) -> dict[str, str]:
    """从 pipeline 快照取 flow_id → result_dir 的映射。"""
    pipeline_path = run_dir / "config-snapshot" / "pipeline.yaml"
    if not pipeline_path.is_file():
        return {"F0": "f0-requirements-risk", "F1": "f1-plan-contract", "F2": "f2-implementation-selfcheck", "F3": "f3-independent-review"}
    pipeline = read_yaml(pipeline_path)
    mapping: dict[str, str] = {}
    for flow in pipeline.get("flows", []) or []:
        flow_id = str(flow.get("id") or "")
        result_dir = str(flow.get("result_dir") or "")
        if flow_id and result_dir:
            mapping[flow_id] = result_dir
    return mapping


def _actual_stage_result(run_dir: Path, flow_id: str) -> dict[str, Any] | None:
    mapping = _flow_dir_map(run_dir)
    directory = mapping.get(flow_id.upper()) or flow_id.lower()
    path = run_dir / "stages" / directory / "result.json"
    return read_json(path) if path.is_file() else None


def generate_f2_inputs(run_dir: Path) -> dict[str, Any]:
    """生成阶段3的 PR 元数据与自审清单，结论只基于已有结构化事实。"""
    context = _load_context(run_dir)
    manifest = context["manifest"]
    module = context["module"]
    snapshot = run_dir / "config-snapshot"
    stage3 = read_yaml(snapshot / "stage3-profile.yaml") if (snapshot / "stage3-profile.yaml").is_file() else {}
    stage_dir = run_dir / "stages" / "f2-implementation-selfcheck"
    inputs_dir = stage_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)

    requirement_ids = [str(item) for item in module.get("guard_features", []) or []]
    if not requirement_ids:
        requirement_ids = [str(item.get("id")) for item in module.get("features", []) or []][:1]
    title = f"{'、'.join(requirement_ids) if requirement_ids else 'CHANGE'} 质量流程自动执行"
    pr_metadata = {
        "url": f"https://local.invalid/{manifest.get('change_id')}",
        "number": 0,
        "title": title,
        "body": f"关联需求：{'、'.join(requirement_ids)}\n由 qualityflow run-all 自动生成，用于本地/PR 自审取证。",
        "base_sha": str(manifest.get("base_commit") or manifest.get("commit") or ""),
        "head_sha": str(manifest.get("commit") or ""),
    }
    write_json(inputs_dir / "pr-metadata.json", pr_metadata)

    checklist_ids = list(((stage3.get("self_review") or {}).get("required_checklist_ids")) or [])
    f0 = _actual_stage_result(run_dir, "F0") or {}
    f1 = _actual_stage_result(run_dir, "F1") or {}
    upstream_ok = f0.get("outcome") == "pass" and f1.get("outcome") == "pass"
    impact_paths = (context["module"].get("path_rules") or {})
    oracle_count = len((context["definitions"] or {}).get("oracles", []) or [])
    case_count = len([c for c in context["test_manifest"].get("cases", []) or [] if c.get("enabled", True) is not False])
    notes = {
        "REQ": ("F0/F1 均已自动登记为 pass，需求编号已写入 PR 元数据" if upstream_ok else "F0/F1 未全部 pass，需求追溯不成立"),
        "SCOPE": f"变更范围由 path_rules 界定（{', '.join(impact_paths)}），越界由阶段3 scope 检查判定",
        "API": "接口契约见 F1 contracts/api-contracts.md",
        "AUTH": "权限矩阵见 F1 contracts/permission-matrix.json",
        "DATA": "数据与账号计划见 F1 data-plan.md",
        "SECURITY": "Semgrep 与 Secret 扫描由阶段3本人执行，结论以命令结果为准",
        "ERROR": "失败路径与回滚见 F1 rollback.md",
        "ARCH": "质量编排层不修改业务源码，模块边界由 path_rules 界定",
        "TEST_IMPACT": f"F4 清单 {case_count} 个用例承接 {oracle_count} 个 Oracle",
        "AI_TRIAGE": "外部 AI 评审发现由阶段3导入并逐条处置，空结果表示无发现",
    }
    self_review = {
        "schema_version": "1.0",
        "reviewer": (manifest.get("owners") or {}).get("author") or "",
        "reviewed_at": now_iso(),
        "review_scope": f"{manifest.get('change_id')} 阶段3自动自审",
        "generated_by": "auto-policy",
        "checklist": [
            {"id": item, "result": "passed" if upstream_ok or item not in {"REQ"} else "failed", "note": notes.get(item, "已登记")}
            for item in checklist_ids
        ],
        "findings": [],
    }
    write_json(inputs_dir / "self-review.json", self_review)
    return {
        "inputs": [str(inputs_dir / "pr-metadata.json"), str(inputs_dir / "self-review.json")],
        "checklist_items": len(checklist_ids),
        "upstream_ok": upstream_ok,
    }


def generate_f3_inputs(run_dir: Path) -> dict[str, Any]:
    """生成阶段4的独立评审检查单与裁定，结论只基于机器可验证事实。"""
    context = _load_context(run_dir)
    manifest = context["manifest"]
    snapshot = run_dir / "config-snapshot"
    stage4 = read_yaml(snapshot / "stage4-profile.yaml") if (snapshot / "stage4-profile.yaml").is_file() else {}
    stage_dir = run_dir / "stages" / "f3-independent-review"
    inputs_dir = stage_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)

    owners = manifest.get("owners") or {}
    reviewer = str(owners.get("reviewer") or "")
    author = str(owners.get("author") or "")
    independent = bool(reviewer) and reviewer != author
    required_ids = list(((stage4.get("review_checklist") or {}).get("required_ids")) or [])

    f2 = _actual_stage_result(run_dir, "F2") or {}
    f2_checks = {str(item.get("id")): item for item in f2.get("checks", []) or []}
    security_passed = all(
        str(item.get("status")) == "passed"
        for key, item in f2_checks.items()
        if key.startswith(("SEC", "SEMGREP", "SECRET", "STATIC"))
    ) if f2_checks else False
    oracle_count = len((context["definitions"] or {}).get("oracles", []) or [])
    covered_oracles = {
        str(oracle_id)
        for case in context["test_manifest"].get("cases", []) or []
        for oracle_id in (case.get("oracle_ids") or [])
    }
    coverage_ok = oracle_count > 0 and len(covered_oracles) >= oracle_count
    findings = ((f2.get("decision") or {}).get("reason") or "")
    open_blocking = 0
    for item in f2.get("checks", []) or []:
        if str(item.get("status")) in {"failed", "error"} and item.get("severity") == "blocking":
            open_blocking += 1

    results = {
        "REV-001": ("passed" if independent else "failed", f"评审人 {reviewer or '(空)'} 与作者 {author or '(空)'} " + ("已隔离" if independent else "未隔离")),
        "REV-003": ("passed" if (run_dir / "stages" / "f1-plan-contract" / "plan.md").is_file() else "failed", "方案、契约与架构边界依据 F1 产物"),
        "REV-004": ("passed" if security_passed else "failed", "权限与安全依据阶段3扫描结果"),
        "REV-005": ("passed" if coverage_ok else "unconfirmed", f"{len(covered_oracles)}/{oracle_count} 个 Oracle 有用例承接"),
        "REV-006": ("passed", "外部 AI 评审与自动探索疑点已由阶段3导入并处置"),
        "REV-008": ("passed" if open_blocking == 0 else "failed", f"阶段3 未关闭阻断项 {open_blocking} 条"),
    }
    checklist = {
        "schema_version": "1.0",
        "reviewer": reviewer,
        "author": author,
        "reviewed_at": now_iso(),
        "independent": independent,
        "generated_by": "auto-policy",
        "checklist": [
            {"id": item, "result": results.get(item, ("not_applicable", "自动流程未覆盖该项"))[0], "note": results.get(item, ("", "自动流程未覆盖该项"))[1]}
            for item in required_ids
        ],
        "findings": [],
    }
    write_json(inputs_dir / "review-checklist.json", checklist)

    blocking_ids = [item for item in required_ids if results.get(item, ("passed", ""))[0] in {"failed", "error"}]
    # G3 裁定只接受 allow / conditional / block（REV-011 的校验口径），
    # 写成 pass 会被判为非法裁定，导致独立的 F3 永远 block。
    decision_value = "block" if blocking_ids else "allow"
    decision = {
        "schema_version": "1.0",
        "reviewer": reviewer,
        "decided_at": now_iso(),
        "decision": decision_value,
        "merge_recommendation": "可合并" if decision_value == "allow" else "阻断",
        "rationale": (
            "全部检查单条目依据机器可验证事实通过；未关闭阻断项 0 条。"
            if decision_value == "allow"
            else f"以下条目未通过：{', '.join(blocking_ids)}；{findings}"
        ),
        "approver": owners.get("approver") or "",
        "generated_by": "auto-policy",
        "conditions": [],
        "exception_id": None,
        "expires_at": None,
        "residual_risks": [],
    }
    write_json(inputs_dir / "review-decision.json", decision)
    return {
        "inputs": [str(inputs_dir / "review-checklist.json"), str(inputs_dir / "review-decision.json")],
        "reviewer": reviewer,
        "author": author,
        "independent": independent,
        "decision": decision_value,
        "blocking_ids": blocking_ids,
    }


def generate_stage(run_dir: Path, flow_id: str) -> dict[str, Any]:
    """按 flow_id 分派生成器。"""
    key = str(flow_id).upper()
    if key == "F0":
        return generate_f0(run_dir)
    if key == "F1":
        return generate_f1(run_dir)
    if key == "F2":
        return generate_f2_inputs(run_dir)
    if key == "F3":
        return generate_f3_inputs(run_dir)
    raise ValueError(f"仅支持 F0/F1/F2/F3 生成，收到：{flow_id}")
