# -*- coding: utf-8 -*-
"""F4 环境快照和账号矩阵校验。

密码不得写入质量仓库。本模块只接受环境变量、密钥管理器等外部引用。
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .f4_common import validate_path_reference


def _parse_time(value: Any) -> datetime | None:
    """解析 ISO 时间，无法解析时返回 None。"""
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


def _looks_like_secret(value: Any) -> bool:
    """粗略识别包含明文密码的 DSN。"""
    text = str(value or "")
    if "://" not in text:
        return False
    prefix, rest = text.split("://", 1)
    if prefix not in {"mysql", "mariadb", "jdbc:mysql", "postgres", "postgresql"}:
        return False
    authority = rest.split("/", 1)[0]
    return ":" in authority and "@" in authority


def validate_environment_snapshot(
    document: dict[str, Any] | None,
    *,
    manifest: dict[str, Any],
    profile: dict[str, Any],
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """校验环境快照是否绑定当前运行、非生产且支持只读取证。"""
    env_config = profile.get("environment", {}) or {}
    required_services = [str(item) for item in env_config.get("required_services", []) or []]
    freshness_hours = float(env_config.get("freshness_hours", 24) or 24)
    if not isinstance(document, dict):
        return {
            "status": "not_run",
            "message": "缺少当前环境快照；不得使用历史环境指纹代替",
            "details": {"required_services": required_services},
        }

    problems: list[str] = []
    blocking: list[str] = []
    if document.get("version") not in {"1.0", 1}:
        problems.append("环境快照 version 非法")
    if document.get("current") is not True:
        blocking.append("环境快照未标记 current=true")
    expected = {
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
    }
    for key, value in expected.items():
        if document.get(key) != value:
            blocking.append(f"环境快照 {key} 与 manifest 不一致")
    if document.get("production") is not False:
        problems.append("必须显式声明 production=false，禁止把生产环境当作验收环境")
    captured = _parse_time(document.get("captured_at"))
    if captured is None:
        blocking.append("环境快照缺少可解析的 captured_at")
    else:
        now = datetime.now(timezone.utc)
        age_hours = (now - captured.astimezone(timezone.utc)).total_seconds() / 3600
        if age_hours < -1 or age_hours > freshness_hours:
            blocking.append(f"环境快照已过期或时间异常：{age_hours:.1f} 小时")

    services = document.get("services") if isinstance(document.get("services"), dict) else {}
    for service in required_services:
        item = services.get(service)
        if not isinstance(item, dict):
            blocking.append(f"缺少必需服务状态：{service}")
        elif item.get("status") != "passed":
            blocking.append(f"必需服务 {service} 未通过健康检查")
        elif not item.get("evidence_path"):
            blocking.append(f"必需服务 {service} 缺少健康检查证据")
        else:
            blocking.extend(
                validate_path_reference(
                    item.get("evidence_path"),
                    run_dir=run_dir,
                    label=f"服务 {service} 健康检查证据",
                )
            )

    database = document.get("database") if isinstance(document.get("database"), dict) else {}
    if database.get("read_only") is not True:
        problems.append("数据库账号未声明 read_only=true")
    probe = database.get("probe") if isinstance(database.get("probe"), dict) else {}
    if probe.get("status") != "passed":
        blocking.append("只读数据库探测未通过")
    if not probe.get("evidence_path"):
        blocking.append("只读数据库探测缺少证据")
    else:
        blocking.extend(
            validate_path_reference(
                probe.get("evidence_path"),
                run_dir=run_dir,
                label="只读数据库探测证据",
            )
        )
    if not database.get("dsn_ref"):
        blocking.append("数据库只读连接缺少外部 dsn_ref")
    if _looks_like_secret(database.get("dsn")) or _looks_like_secret(database.get("dsn_ref")):
        problems.append("数据库 DSN 含明文账号密码，必须改用外部密钥引用")

    data = document.get("data") if isinstance(document.get("data"), dict) else {}
    for key, label in (
        ("seed_version", "数据种子版本"),
        ("isolation_id", "数据隔离标识"),
        ("cleanup_plan", "数据清理方案"),
    ):
        if not data.get(key):
            blocking.append(f"缺少{label}")
    if data.get("isolated") is not True:
        blocking.append("测试数据未声明 isolated=true")

    if problems:
        status = "failed"
        message = "；".join(problems + blocking)
    elif blocking:
        status = "unconfirmed"
        message = "；".join(blocking)
    else:
        status = "passed"
        message = "环境快照绑定当前运行、非生产、只读数据库和数据隔离条件完整"
    return {
        "status": status,
        "message": message,
        "details": {
            "required_services": required_services,
            "problems": problems,
            "blocking": blocking,
        },
    }


def validate_account_matrix(
    document: dict[str, Any] | None,
    *,
    manifest: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    """校验角色账号矩阵完整且只包含凭据引用。"""
    account_config = profile.get("accounts", {}) or {}
    required_roles = [str(item) for item in account_config.get("required_roles", []) or []]
    if not isinstance(document, dict):
        return {
            "status": "not_run",
            "message": "缺少账号矩阵；不得用匿名或借用账号执行 P0 权限验证",
            "details": {"required_roles": required_roles},
        }

    problems: list[str] = []
    blocking: list[str] = []
    if document.get("version") not in {"1.0", 1}:
        problems.append("账号矩阵 version 非法")
    if document.get("current") is not True:
        blocking.append("账号矩阵未标记 current=true")
    if not document.get("account_matrix_version"):
        blocking.append("账号矩阵缺少 account_matrix_version")
    expected_identity = {
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
    }
    for key, expected in expected_identity.items():
        if document.get(key) != expected:
            blocking.append(f"账号矩阵 {key} 未绑定当前运行")

    users = document.get("users")
    if not isinstance(users, list):
        problems.append("账号矩阵 users 必须是数组")
        users = []
    by_role: dict[str, dict[str, Any]] = {}
    for item in users:
        if not isinstance(item, dict):
            problems.append("账号矩阵存在非对象用户项")
            continue
        for secret_key in ("password", "token", "secret", "api_key", "cookie"):
            if item.get(secret_key):
                problems.append(f"账号矩阵角色 {item.get('role')} 含明文 {secret_key}")
        role = str(item.get("role") or "").strip()
        if not role:
            problems.append("账号矩阵用户缺少 role")
            continue
        by_role[role] = item

    for role in required_roles:
        item = by_role.get(role)
        if not item:
            blocking.append(f"缺少必需角色：{role}")
            continue
        if item.get("available") is not True:
            blocking.append(f"角色 {role} 账号不可用")
        credential_ref = str(item.get("credential_ref") or "")
        if not credential_ref:
            blocking.append(f"角色 {role} 缺少 credential_ref")
        elif not (
            credential_ref.startswith("env://")
            or credential_ref.startswith("secret://")
            or credential_ref.startswith("vault://")
        ):
            blocking.append(f"角色 {role} 的 credential_ref 不是受支持的外部引用")

    if problems:
        status = "failed"
        message = "；".join(problems + blocking)
    elif blocking:
        status = "unconfirmed"
        message = "；".join(blocking)
    else:
        status = "passed"
        message = f"账号矩阵覆盖 {len(required_roles)} 个必需角色且仅保存外部凭据引用"
    return {
        "status": status,
        "message": message,
        "details": {"required_roles": required_roles, "roles": sorted(by_role)},
    }
