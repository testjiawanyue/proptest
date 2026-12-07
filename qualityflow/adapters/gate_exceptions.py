# -*- coding: utf-8 -*-
"""门禁例外（conditional_pass / waive）与红线的共用判定。

三个阶段的结论算法、上游传递和 ``validate-run`` 必须共用同一套规则，
否则会出现三种假通过：

1. 上游放行、下游仍按 ``== pass`` 拒绝，链条永远停在 ``not_run``；
2. 结论写成 ``conditional_pass``，但 ``exception_scope`` 为空或覆盖了红线；
3. 例外只写在 ``result.md``，``result.json`` 里没有可校验的字段。
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

EXCEPTION_OUTCOMES = frozenset({"conditional_pass", "waive"})
PASSING_OUTCOMES = frozenset({"pass"}) | EXCEPTION_OUTCOMES
BLOCKING_STATUSES = frozenset({"failed", "unconfirmed", "skipped"})
# 工具崩溃、环境不可用属于``error``，不能靠例外转成通过，否则会把"没跑成"洗成"已评估"。
NON_WAIVABLE_STATUSES = frozenset({"error"})


def parse_iso_datetime(value: Any) -> datetime | None:
    """解析带或不带时区的 ISO 时间。"""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def is_expired(value: Any) -> bool:
    """期限缺失、不可解析或早于当前时间时返回 True。"""
    parsed = parse_iso_datetime(value)
    return parsed is None or parsed <= datetime.now(timezone.utc)


def exception_scope(decision: dict[str, Any] | None) -> list[str]:
    """读取例外范围，容忍字符串和重复项。"""
    raw = (decision or {}).get("exception_scope")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple, set)):
        return []
    result: list[str] = []
    for item in raw:
        text = str(item or "").strip()
        if text and text not in result:
            result.append(text)
    return result


def redline_ids(gate: dict[str, Any] | None) -> set[str]:
    """返回门禁配置中标记为红线的检查 ID。"""
    return {
        str(item.get("id"))
        for item in (gate or {}).get("checks", []) or []
        if isinstance(item, dict) and item.get("redline") is True
    }


def evaluate_exception(
    decision: dict[str, Any] | None,
    *,
    redline: set[str] | None = None,
) -> dict[str, Any]:
    """判断例外登记是否可用，并给出可用于报告的原因。"""
    decision = decision or {}
    scope = exception_scope(decision)
    reasons: list[str] = []
    exception_id = str(decision.get("exception_id") or "").strip()
    expires_at = decision.get("expires_at")
    if not exception_id:
        reasons.append("缺少 exception_id")
    if is_expired(expires_at):
        reasons.append(f"expires_at 缺失或已过期：{expires_at}")
    if not scope:
        reasons.append("exception_scope 为空")
    hit = sorted(set(scope) & set(redline or set()))
    if hit:
        reasons.append(f"exception_scope 覆盖红线检查：{', '.join(hit)}")
    return {
        "usable": not reasons,
        "scope": scope,
        "reasons": reasons,
        "redline_hit": hit,
        "exception_id": exception_id or None,
        "expires_at": expires_at,
    }


def resolve_outcome(
    *,
    status_by_id: dict[str, str],
    required_ids: set[str] | None = None,
    decision: dict[str, Any] | None = None,
    redline: set[str] | None = None,
    upstream_ok: bool = True,
    extra_blocking: list[str] | None = None,
    inherited_blockers: list[str] | None = None,
) -> dict[str, Any]:
    """按「先剔除 scope、再判定、红线优先」计算阶段结论。

    ``inherited_blockers`` 表示上游未放行带来的阻断。它只限制本阶段可写的最高
    结论（``block``），不参与任何检查项的状态判定——下游的验证执行与自身的
    失败必须分别记录，不能因为上游变红就把下游结果改写成未执行。

    返回结论、阻断明细和例外状态，供各阶段 ``result.json`` 直接落盘。
    """
    info = evaluate_exception(decision, redline=redline)
    covered = set(info["scope"])
    required = set(required_ids if required_ids is not None else status_by_id)
    inherited = [str(item).strip() for item in (inherited_blockers or []) if str(item).strip()]
    if not upstream_ok and not inherited:
        inherited = ["上游门禁未放行"]

    errors = [
        cid for cid in required
        if status_by_id.get(cid) in NON_WAIVABLE_STATUSES and cid not in covered
    ]
    covered_errors = [
        cid for cid in required
        if status_by_id.get(cid) in NON_WAIVABLE_STATUSES and cid in covered
    ]
    blocking = [
        cid for cid in required
        if status_by_id.get(cid) in BLOCKING_STATUSES and cid not in covered
    ]
    pending = [
        cid for cid in required
        if status_by_id.get(cid) == "not_run" and cid not in covered
    ]
    # scope 里列出、但确实未通过的检查：只有这些才算"被豁免"，决定是否值得写 conditional_pass。
    covered_blocking = [
        cid for cid in required
        if cid in covered and status_by_id.get(cid) != "passed"
    ]
    extra = list(extra_blocking or [])
    notes: list[str] = []

    if info["redline_hit"]:
        outcome = "block"
        notes.append(info["reasons"][-1])
    elif covered_errors:
        outcome = "block"
        notes.append(f"error 状态不可豁免：{', '.join(sorted(covered_errors))}")
    elif errors:
        outcome = "block"
        notes.append(f"存在 error 检查：{', '.join(sorted(errors))}")
    elif blocking:
        outcome = "block"
        notes.append(f"未通过且不在例外范围：{', '.join(sorted(blocking))}")
    elif extra:
        outcome = "block"
        notes.append("存在未关闭的阻断发现：" + "；".join(extra))
    elif pending:
        outcome = "not_run"
        notes.append(f"未执行且不在例外范围：{', '.join(sorted(pending))}")
    elif covered_blocking:
        if info["usable"]:
            outcome = "conditional_pass"
            notes.append(
                f"条件通过，例外 {info['exception_id']} 覆盖 {', '.join(sorted(covered_blocking))}，"
                f"到期 {info['expires_at']}"
            )
        else:
            outcome = "block"
            notes.append("例外不可用：" + "；".join(info["reasons"]))
    else:
        outcome = "pass"
        if info["scope"]:
            notes.append("exception_scope 未覆盖任何未通过检查，按 pass 记录")

    # 上游未放行只封顶结论，不改任何检查项状态：本阶段的发现已经各自记录。
    if inherited:
        if outcome != "block":
            outcome = "block"
        notes.append("继承上游阻断：" + "；".join(inherited))

    return {
        "outcome": outcome,
        "inherited_blockers": inherited,
        "exception": info,
        "covered": sorted(covered_blocking),
        "blocking": sorted(blocking),
        "errors": sorted(errors),
        "pending": sorted(pending),
        "notes": notes,
    }


def load_stage_gate(run_dir: Path, stage: dict[str, Any] | None) -> dict[str, Any] | None:
    """从运行目录的配置快照读取某一阶段的原始门禁配置。"""
    if not stage:
        return None
    path = Path(run_dir) / str(stage.get("config_path") or "")
    if not str(stage.get("config_path") or "").strip() or not path.exists():
        return None
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return document if isinstance(document, dict) else None


def upstream_gate_state(
    result: dict[str, Any] | None,
    *,
    gate: dict[str, Any] | None = None,
    label: str = "上游阶段",
) -> dict[str, Any]:
    """判断上游结论能否放行下游。

    ``conditional_pass`` 只有在例外可查、未过期且不覆盖红线时才放行，
    并且把例外号和到期日带进下游 message，避免"条件通过"被当成"通过"。
    """
    payload = result or {}
    outcome = str(payload.get("outcome") or "")
    decision = payload.get("decision") if isinstance(payload.get("decision"), dict) else {}
    if outcome == "pass":
        return {
            "ok": True,
            "outcome": outcome,
            "conditional": False,
            "message": f"{label} 已通过",
            "exception": None,
        }
    if outcome in EXCEPTION_OUTCOMES:
        info = evaluate_exception(decision, redline=redline_ids(gate))
        if info["usable"]:
            return {
                "ok": True,
                "outcome": outcome,
                "conditional": True,
                "message": (
                    f"{label} 以条件通过放行，例外 {info['exception_id']} 到期 {info['expires_at']}，"
                    f"覆盖 {', '.join(info['scope'])}"
                ),
                "exception": info,
            }
        return {
            "ok": False,
            "outcome": outcome,
            "conditional": False,
            "message": f"{label} 结论为 {outcome}，但例外不可用：{'；'.join(info['reasons'])}",
            "exception": info,
        }
    return {
        "ok": False,
        "outcome": outcome,
        "conditional": False,
        "message": f"{label} 当前结论为 {outcome or '<empty>'}，不得越过该门禁",
        "exception": None,
    }
