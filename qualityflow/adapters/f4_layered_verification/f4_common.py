# -*- coding: utf-8 -*-
"""F4 分层验证共用工具。

本模块只处理机器契约、路径、状态和证据归一化，不包含订单业务判断。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from adapters.f2_pr_selfcheck.common import (
    evidence,
    now_iso,
    read_json,
    sha256_file,
    write_json,
    write_text,
)

LAYER_IDS = ("L0", "L1", "L2", "L3", "L4", "L5", "L4-lite", "L0-lite")
CHECK_STATUSES = {"passed", "failed", "error", "unconfirmed", "not_run", "skipped"}
BLOCKING_DEFECT_CLASSES = {
    "real-defect",
    "requirement-gap",
    "data-issue",
    "tool-error",
}
CLOSED_DEFECT_STATUSES = {"resolved", "false-positive", "duplicate", "accepted-risk", "no-fix"}
EVIDENCE_TYPE_ALIASES = {
    "ui": "ui",
    "screenshot": "ui",
    "trace": "ui",
    "api": "api",
    "http": "api",
    "db": "db",
    "database": "db",
    "db-optional": "db",
    "file": "file",
    "files": "file",
    "file-content": "file",
    "mail-file": "file",
    "xlsx": "file",
    "pdf": "file",
    "permission": "permission",
    "permissions": "permission",
    "auth": "permission",
    "concurrency": "concurrency",
    "idempotency": "concurrency",
    "manual": "manual",
    "junit": "junit",
    "node-test": "node-test",
}


def normalize_evidence_type(value: Any) -> str:
    """把不同测试来源的证据类型归一为 F4 统一类型。"""
    text = str(value or "").strip().lower()
    return EVIDENCE_TYPE_ALIASES.get(text, text)


def evidence_types(items: list[Any]) -> set[str]:
    """从字符串或证据对象列表提取统一证据类型。"""
    result: set[str] = set()
    for item in items or []:
        if isinstance(item, str):
            result.add(normalize_evidence_type(item))
        elif isinstance(item, dict):
            result.add(normalize_evidence_type(item.get("type") or item.get("source")))
    result.discard("")
    return result


def status_from_bools(*, failed: bool = False, error: bool = False, incomplete: bool = False) -> str:
    """按失败关闭顺序计算状态。"""
    if error:
        return "error"
    if failed:
        return "failed"
    if incomplete:
        return "unconfirmed"
    return "passed"


def worst_status(statuses: list[str]) -> str:
    """合并多个状态；error/failed 优先于证据不足。"""
    values = [value for value in statuses if value]
    for candidate in ("error", "failed", "unconfirmed", "not_run", "skipped"):
        if candidate in values:
            return candidate
    return "passed"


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


def _inline_or_path(raw_value: str, base_dir: Path) -> tuple[Any, dict[str, Any]]:
    """支持 JSON 内联值、绝对路径、相对路径和 env:// 引用。"""
    raw_value = str(raw_value or "").strip()
    if not raw_value:
        raise ValueError("输入引用为空")
    if raw_value.startswith("env://"):
        name = raw_value[len("env://") :]
        resolved = os.environ.get(name, "").strip()
        if not resolved:
            raise ValueError(f"环境变量未设置：{name}")
        raw_value = resolved
    if raw_value.lstrip().startswith(("{", "[")):
        try:
            return json.loads(raw_value), {"kind": "inline", "path": None, "sha256": None}
        except Exception as exc:
            raise ValueError(f"内联 JSON 无法解析：{exc}") from exc
    path = Path(raw_value)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    if not path.exists():
        raise ValueError(f"输入文件不存在：{path}")
    return read_json(path), {
        "kind": "file",
        "path": str(path),
        "sha256": sha256_file(path),
    }


def load_document(
    value: str | Path | dict[str, Any] | None,
    *,
    run_dir: Path,
    base_dir: Path | None = None,
    label: str,
) -> tuple[Any | None, dict[str, Any] | None]:
    """加载外部输入并返回文档与来源信息。"""
    if value is None:
        return None, None
    if isinstance(value, dict):
        return value, {"kind": "memory", "path": None, "sha256": None, "label": label}
    try:
        document, provenance = _inline_or_path(str(value), base_dir or run_dir)
    except Exception as exc:
        return None, {
            "kind": "missing",
            "path": str(value),
            "sha256": None,
            "label": label,
            "error": str(exc),
        }
    provenance["label"] = label
    return document, provenance


def resolve_configured_path(value: str | None, base_dir: Path) -> Path | None:
    """解析配置中的绝对或相对路径。"""
    if not value:
        return None
    path = Path(str(value))
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    return path


def artifact_evidence(path: Path, *, run_dir: Path, evidence_type: str, description: str) -> dict[str, Any]:
    """生成指向当前运行产物的标准证据对象。"""
    return evidence(path, evidence_type=evidence_type, description=description, root=run_dir)


def resolve_run_relative_path(value: Any, run_dir: Path) -> Path | None:
    """把证据路径解析为当前运行目录内的绝对路径。

    质量证据必须留在本次 run 目录内，避免把业务仓库、历史报告或任意外部
    文件冒充当前运行证据。绝对路径只有落在 run 目录内才被接受。
    """
    text = str(value or "").strip()
    if not text:
        return None
    path = Path(text)
    if not path.is_absolute():
        path = run_dir / path
    try:
        resolved = path.resolve()
        resolved.relative_to(run_dir.resolve())
    except (OSError, ValueError):
        return None
    return resolved


def validate_evidence_items(
    items: list[Any],
    *,
    run_dir: Path | None,
    label: str,
    require_sha256: bool = True,
) -> list[str]:
    """校验标准证据对象的存在性、运行目录边界和摘要。

    外部测试结果只有同时在当前运行目录内存在且摘要一致时，才能作为 F4
    证据。传入 ``run_dir=None`` 时只做结构检查，供纯适配器单元测试使用。
    """
    errors: list[str] = []
    if not isinstance(items, list):
        return [f"{label} evidence 必须是数组"]
    for index, item in enumerate(items):
        item_label = f"{label}[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{item_label} 必须是证据对象，不能使用占位字符串")
            continue
        item_type = normalize_evidence_type(item.get("type") or item.get("source"))
        if not item_type:
            errors.append(f"{item_label} 缺少 type/source")
        path_value = item.get("path")
        if not path_value:
            errors.append(f"{item_label} 缺少 path")
            continue
        if run_dir is None:
            continue
        target = resolve_run_relative_path(path_value, run_dir)
        if target is None:
            errors.append(f"{item_label} path 必须位于当前运行目录内：{path_value}")
            continue
        if not target.exists():
            errors.append(f"{item_label} 证据文件不存在：{path_value}")
            continue
        if not target.is_file():
            errors.append(f"{item_label} 证据路径必须是文件：{path_value}")
            continue
        expected_hash = str(item.get("sha256") or "").strip().lower()
        actual_hash = sha256_file(target)
        if require_sha256 and not expected_hash:
            errors.append(f"{item_label} 文件证据缺少 sha256：{path_value}")
        elif expected_hash and expected_hash != actual_hash:
            errors.append(f"{item_label} sha256 与当前文件不一致：{path_value}")
    return errors


def validate_path_reference(value: Any, *, run_dir: Path | None, label: str) -> list[str]:
    """校验单个运行内证据路径引用。"""
    if run_dir is None:
        return [] if str(value or "").strip() else [f"{label} 缺少证据路径"]
    target = resolve_run_relative_path(value, run_dir)
    if target is None:
        return [f"{label} 必须引用当前运行目录内的文件"]
    if not target.exists():
        return [f"{label} 引用文件不存在：{value}"]
    if not target.is_file():
        return [f"{label} 必须引用文件而不是目录：{value}"]
    return []


def sanitize_account_matrix(document: dict[str, Any] | None) -> dict[str, Any]:
    """从账号矩阵中移除任何意外出现的明文凭据字段。"""
    result = json.loads(json.dumps(document or {}, ensure_ascii=False))
    users = result.get("users")
    if isinstance(users, list):
        for item in users:
            if not isinstance(item, dict):
                continue
            for secret_key in ("password", "token", "secret", "api_key", "cookie"):
                item.pop(secret_key, None)
    return result


def now_or_default(value: Any) -> str:
    """返回输入时间或当前时间。"""
    return str(value or now_iso())
