# -*- coding: utf-8 -*-
"""F4 业务 Oracle 评估。

Oracle 通过必须同时满足：定义存在、必需断言完整、当前证据有效、所需证据源齐全。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .f4_common import evidence_types, normalize_evidence_type, validate_evidence_items, validate_path_reference


def _resolve_selector(document: Any, selector: str | None) -> Any:
    """支持 $.a.b 和 a.b 形式的简单 JSON 选择器。"""
    if not selector:
        return document
    value = document
    text = selector[2:] if selector.startswith("$.") else selector.lstrip("$")
    for part in text.split("."):
        if not part:
            continue
        match = re.fullmatch(r"([^\[]+)(?:\[(\d+)\])?", part)
        if not match:
            raise ValueError(f"不支持的选择器片段：{part}")
        key, index = match.groups()
        if isinstance(value, dict):
            value = value.get(key)
        else:
            raise ValueError(f"选择器无法应用于非对象：{selector}")
        if index is not None:
            if not isinstance(value, list):
                raise ValueError(f"选择器索引不是数组：{selector}")
            value = value[int(index)]
    return value


def _shorten_assertion_ids(ids: list[str]) -> str:
    """把连续断言 ID 压成区间，如 ``RET-X-01-A1–A6``。"""
    if not ids:
        return "-"
    if len(ids) == 1:
        return ids[0]
    first, last = ids[0], ids[-1]
    head_first, _, tail_first = first.rpartition("-")
    head_last, _, tail_last = last.rpartition("-")
    if head_first and head_first == head_last and tail_first != tail_last:
        return f"{first}–{tail_last}"
    return "、".join(ids)


def compare_assertion(assertion: dict[str, Any], actual_document: Any = None) -> dict[str, Any]:
    """按显式状态或 expected/actual 计算单条断言结果。"""
    status = str(assertion.get("status") or "").strip().lower()
    if status in {"pass", "passed", "ok", "success"}:
        return {"status": "passed", "message": "断言显式通过"}
    if status in {"fail", "failed", "failure"}:
        return {"status": "failed", "message": "断言显式失败"}
    if status in {"blocked", "unconfirmed"}:
        # 保留上游给出的具体原因（如“本轮未产出该断言的执行证据；关联用例 X 未执行”），
        # 只回写“断言状态为 unconfirmed”等于把信息抹掉。
        return {
            "status": "unconfirmed",
            "message": str(assertion.get("message") or "").strip() or f"断言状态为 {status}",
        }
    if status in {"not_run", "skipped", "error"}:
        return {
            "status": status,
            "message": str(assertion.get("message") or "").strip() or f"断言状态为 {status}",
        }
    if "passed" in assertion:
        passed = assertion.get("passed") is True
        return {
            "status": "passed" if passed else "failed",
            "message": "断言 passed 标志为真" if passed else "断言 passed 标志为假",
        }
    if "expected" not in assertion:
        return {"status": "unconfirmed", "message": "断言缺少状态、expected/actual 或 passed 标志"}
    actual = assertion.get("actual")
    if actual is None and assertion.get("selector") and actual_document is not None:
        try:
            actual = _resolve_selector(actual_document, str(assertion.get("selector")))
        except Exception as exc:
            return {"status": "error", "message": f"断言选择器执行失败：{exc}"}
    expected = assertion.get("expected")
    operator = str(assertion.get("operator") or "equals").lower()
    try:
        if operator == "equals":
            passed = actual == expected
        elif operator == "not_equals":
            passed = actual != expected
        elif operator == "contains":
            passed = expected in actual
        elif operator in {"gte", "greater_or_equal"}:
            passed = actual >= expected
        elif operator in {"lte", "less_or_equal"}:
            passed = actual <= expected
        elif operator == "truthy":
            passed = bool(actual)
        elif operator == "exists":
            passed = actual is not None
        elif operator == "regex":
            passed = re.search(str(expected), str(actual)) is not None
        else:
            return {"status": "error", "message": f"不支持的断言操作符：{operator}"}
    except Exception as exc:
        return {"status": "error", "message": f"断言比较异常：{exc}"}
    return {
        "status": "passed" if passed else "failed",
        "message": f"expected={expected!r}, actual={actual!r}, operator={operator}",
        "expected": expected,
        "actual": actual,
    }


def _oracle_result_map(document: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """读取 Oracle 结果字典。"""
    result: dict[str, dict[str, Any]] = {}
    for item in (document or {}).get("oracle_results", []) or []:
        if isinstance(item, dict) and item.get("oracle_id"):
            result[str(item["oracle_id"])] = item
    return result


def _required_evidence(
    definition: dict[str, Any],
    assertions: list[Any],
) -> list[str]:
    """计算某个 Oracle 必需的证据类型。

    优先按断言自己声明的来源求并集：一条断言要什么证据，就只需要那类证据。
    Oracle 定义里的 ``evidence`` 只在断言没有标注来源时作为兜底，避免"缺一类
    截图就把全部已通过断言判成未确认"。``required_evidence`` 用于显式追加。
    """
    explicit = {
        normalize_evidence_type(item)
        for item in definition.get("required_evidence", []) or []
        if normalize_evidence_type(item)
    }
    declared = {
        normalize_evidence_type(item)
        for item in definition.get("evidence", []) or []
        if str(item) != "db-optional"
    }
    sources: set[str] = set()
    for item in assertions:
        if not isinstance(item, dict):
            continue
        for part in re.split(r"[+,/]", str(item.get("source") or "")):
            value = normalize_evidence_type(part.strip())
            if value:
                sources.add(value)
    if sources:
        return sorted(sources | explicit)
    return sorted(declared | explicit)


def evaluate_oracles(
    *,
    source_document: dict[str, Any] | None,
    results_document: dict[str, Any] | None,
    required_ids: list[str],
    optional_ids: list[str],
    manifest: dict[str, Any],
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """评估全部必需和候选 Oracle，并输出门禁检查和归一化结果。"""
    definitions = {
        str(item.get("id")): item
        for item in (source_document or {}).get("oracles", []) or []
        if isinstance(item, dict) and item.get("id")
    }
    results = _oracle_result_map(results_document)
    document_current = bool(results_document and results_document.get("current_evidence") is True)
    identity_ok = bool(
        results_document
        and results_document.get("run_id") == manifest.get("run_id")
        and results_document.get("change_id") == manifest.get("change_id")
        and results_document.get("commit") == manifest.get("commit")
        and results_document.get("environment_fingerprint") == (manifest.get("environment") or {}).get("fingerprint")
    )
    normalized: list[dict[str, Any]] = []
    checks: dict[str, dict[str, Any]] = {}
    all_ids = required_ids + [item for item in optional_ids if item not in required_ids]
    for oracle_id in all_ids:
        required = oracle_id in required_ids
        definition = definitions.get(oracle_id)
        result = results.get(oracle_id)
        evaluated_assertions: list[dict[str, Any]] = []
        if not definition:
            status = "not_run"
            message = f"Oracle 定义不存在：{oracle_id}"
        elif results_document is None:
            status = "not_run"
            message = f"Oracle 未执行：{oracle_id}"
        elif not result:
            status = "unconfirmed"
            message = f"Oracle 缺少执行结果：{oracle_id}"
        elif not document_current or not identity_ok:
            status = "unconfirmed"
            message = f"Oracle 结果未标记为当前运行证据：{oracle_id}"
        else:
            required_assertions = definition.get("requiredAssertions", []) or []
            assertions = result.get("assertions") if isinstance(result.get("assertions"), list) else []
            status = "passed"
            assertion_messages: list[str] = []
            assertion_ids = {
                str(item.get("assertion_id"))
                for item in assertions
                if isinstance(item, dict) and item.get("assertion_id")
            }
            expected_assertion_ids = [f"{oracle_id}-A{index + 1}" for index in range(len(required_assertions))]
            missing_assertions = [item for item in expected_assertion_ids if item not in assertion_ids]
            if not required_assertions:
                status = "unconfirmed"
                assertion_messages.append("Oracle 定义没有必需断言")
            elif missing_assertions:
                status = "unconfirmed"
                assertion_messages.append(
                    f"缺少必需断言：{', '.join(missing_assertions)}"
                )
            for index, assertion in enumerate(assertions):
                if not isinstance(assertion, dict):
                    evaluated_assertions.append({"status": "unconfirmed", "message": "断言不是对象"})
                    status = "unconfirmed"
                    continue
                evaluated = {"assertion_id": assertion.get("assertion_id") or f"{oracle_id}-A{index + 1}", **assertion}
                outcome = compare_assertion(assertion, assertion.get("actual_document"))
                evaluated.update(outcome)
                evaluated_assertions.append(evaluated)
                if outcome["status"] == "failed":
                    status = "failed"
                elif outcome["status"] in {"error", "not_run", "unconfirmed"} and status != "failed":
                    status = "unconfirmed" if outcome["status"] != "error" else "error"
                if run_dir is not None and outcome["status"] == "passed":
                    evidence_ref = assertion.get("evidence_ref")
                    if not evidence_ref:
                        status = "unconfirmed" if status != "failed" else status
                        assertion_messages.append(f"{evaluated['assertion_id']} 缺少 evidence_ref")
                    else:
                        path_errors = validate_path_reference(
                            evidence_ref,
                            run_dir=run_dir,
                            label=f"{evaluated['assertion_id']} 断言证据",
                        )
                        if path_errors:
                            status = "unconfirmed" if status != "failed" else status
                            assertion_messages.extend(path_errors)
            if status == "passed":
                required_evidence = _required_evidence(definition, assertions)
                available_evidence = evidence_types(result.get("evidence", []) or [])
                missing = sorted(set(required_evidence) - available_evidence)
                if missing:
                    status = "unconfirmed"
                    assertion_messages.append(f"缺少 Oracle 证据源：{', '.join(missing)}")
                evidence_errors = validate_evidence_items(
                    result.get("evidence", []) or [],
                    run_dir=run_dir,
                    label=f"{oracle_id} Oracle 证据",
                )
                if evidence_errors:
                    status = "unconfirmed"
                    assertion_messages.extend(evidence_errors)
                if result.get("current_evidence") is False:
                    status = "unconfirmed"
                    assertion_messages.append("Oracle 结果显式标记为非当前证据")
            declared_status = str(result.get("status") or "").strip().lower()
            if declared_status in {"failed", "fail"} and status != "failed":
                # 断言级证据没失败、结果文件却标失败：以更严格者为准，并说明来源。
                status = "failed"
                assertion_messages.append(f"Oracle 结果文件标记为 {declared_status}，断言级证据未体现失败")
            elif declared_status == "error" and status not in {"failed", "error"}:
                status = "error"
                assertion_messages.append("Oracle 结果文件标记为 error")
            elif declared_status in {"unconfirmed", "blocked", "not_run", "skipped"} and status == "passed":
                # 断言都通过却被标为未确认/未执行，必须点明，否则是静默降级。
                status = "unconfirmed"
                assertion_messages.append(f"Oracle 结果文件标记为 {declared_status}，但断言级证据全部通过")
            # 不通过时必须逐条说明原因，禁止只给“结论为 unconfirmed”这种无信息文案。
            failed_assertions = [
                item for item in evaluated_assertions if str(item.get("status")) not in {"passed"}
            ]
            expected_total = len(expected_assertion_ids) or len(evaluated_assertions)
            if failed_assertions:
                # 同一原因的多条断言合并展示，避免 6 条重复长句堆在一起。
                groups: dict[str, list[str]] = {}
                for item in failed_assertions:
                    reason = str(item.get("message") or "").strip() or f"状态 {item.get('status')}"
                    groups.setdefault(reason, []).append(str(item.get("assertion_id")))
                parts = [f"{_shorten_assertion_ids(ids)}：{reason}" for reason, ids in groups.items()]
                summary = f"{len(failed_assertions)}/{expected_total} 条必需断言未通过；" + "；".join(parts)
            else:
                summary = ""
            if summary:
                message = summary + ("；" + "；".join(assertion_messages) if assertion_messages else "")
            elif assertion_messages:
                message = "；".join(assertion_messages)
            elif status == "passed":
                message = "Oracle 必需断言、当前证据和副作用证据全部通过"
            else:
                message = f"Oracle 结论为 {status}，但未记录具体原因"
        normalized.append(
            {
                "oracle_id": oracle_id,
                "name": definition.get("name") if definition else None,
                "priority": definition.get("priority") if definition else None,
                "required": required,
                "status": status,
                "message": message,
                "assertions": evaluated_assertions,
                "evidence": (result or {}).get("evidence", []) or [],
            }
        )
        if required:
            checks[oracle_id] = {"status": status, "message": message, "evidence": []}

    return {
        "status": "passed" if checks and all(item["status"] == "passed" for item in checks.values()) else "unconfirmed",
        "checks": checks,
        "normalized": {
            "version": "1.0",
            "current_evidence": document_current,
            "run_id": (results_document or {}).get("run_id"),
            "change_id": (results_document or {}).get("change_id"),
            "commit": (results_document or {}).get("commit"),
            "environment_fingerprint": (results_document or {}).get("environment_fingerprint"),
            "oracle_results": normalized,
        },
    }
