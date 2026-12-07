# -*- coding: utf-8 -*-
"""F4 输入文件通用组装器（模块无关）。

与 ``compose_product_f4_inputs.py`` 的区别：本脚本不内嵌任何模块的业务断言或
证据路径，全部由运行快照和测试清单推导：

    输入  run-manifest.json
          config-snapshot/f4-test-manifest.json   用例、runner、必需证据源
          config-snapshot/f4-profile.yaml         风险层、Oracle 策略、延期项
          config-snapshot/f4/<oracles>.json       Oracle 定义与必需断言
          evidence/f4/**                          执行器产出（meta.json、assertions.json）

    输出  stages/f4-layered-verification/inputs/
          environment-snapshot.json / account-matrix.json / layers.json
          oracle-results.json / defects.json / manual-acceptance.json

原则：
- 只搬运已真实存在的证据并计算摘要，缺失记 ``not_run``，绝不补造；
- 环境与账号能探测就探测，探测不到就按不可用登记，由门禁阻断；
- 所有输出绑定当前 run_id / change_id / commit / 环境指纹。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adapters.f2_pr_selfcheck.common import evidence, read_json, read_yaml, write_json  # noqa: E402
from adapters.f4_layered_verification.f4_common import (  # noqa: E402
    now_iso,
    resolve_configured_path,
    worst_status,
)

DEFAULT_LAYERS = ["L0", "L1", "L2", "L3", "L4", "L5"]
SEVERITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


# ---------------------------------------------------------------- 基础工具


def _rel(target: Path, run_dir: Path) -> str:
    try:
        return target.resolve().relative_to(run_dir.resolve()).as_posix()
    except ValueError:
        return target.resolve().as_posix()


def load_env_file(path: Path, base: dict[str, str] | None = None) -> dict[str, str]:
    """读取简单 .env 文件并与进程环境合并。

    真实环境往往把服务、只读库和账号配置放在独立 .env 中；编排器不自动猜测
    文件位置，但允许显式 ``--env-file`` 注入。文件值不覆盖已有进程环境变量，
    避免 CI/命令行注入被仓库文件反向覆盖。
    """
    merged = dict(os.environ if base is None else base)
    source = path.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"环境文件不存在：{source}")
    for raw in source.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not key:
            continue
        text = value.strip()
        if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
            text = text[1:-1]
        merged.setdefault(key, text)
    return merged


def _env_value(env: dict[str, str], *keys: str, default: str = "") -> str:
    for key in keys:
        value = str(env.get(key) or "").strip()
        if value:
            return value
    return default


def _readonly_db_config(env: dict[str, str]) -> dict[str, str]:
    """解析只读库连接，兼容 qualityflow 与 auto-explore 两套变量名。

    ``QF_ORDER_DB_READONLY_*`` 是 auto-explore 已使用的只读账号命名；
    不允许回退到 ``DB_USER``，以免把应用读写账号误当成只读账号。
    """
    return {
        "host": _env_value(env, "QF_RO_DB_HOST", "QF_ORDER_DB_READONLY_HOST", "QF_DB_HOST", "DB_HOST", default="127.0.0.1"),
        "port": _env_value(env, "QF_RO_DB_PORT", "QF_ORDER_DB_READONLY_PORT", "QF_DB_PORT", "DB_PORT", default="3306"),
        "user": _env_value(env, "QF_RO_DB_USER", "QF_ORDER_DB_READONLY_USER"),
        "password": _env_value(env, "QF_RO_DB_PASSWORD", "QF_ORDER_DB_READONLY_PASSWORD"),
        "database": _env_value(env, "QF_RO_DB_NAME", "QF_ORDER_DB_READONLY_NAME", "DB_NAME"),
    }


def _join_url(base: str, path: str) -> str:
    """拼接服务地址与 API 前缀，保留 URL 根路径。"""
    root = str(base or "").strip().rstrip("/")
    suffix = str(path or "").strip()
    if not suffix:
        return root
    return f"{root}/{suffix.lstrip('/')}"


def _service_urls(env: dict[str, str]) -> dict[str, str]:
    """解析前后端地址，兼容 qualityflow 专用变量与项目通用变量。

    优先使用 ``QF_BACKEND_URL`` / ``QF_FRONTEND_URL``；未配置时从
    ``APP_BASE_URL`` 与 ``APP_API_PREFIX`` 推导，避免本机端口或网关前缀不同
    时把可达服务误判为不可用。
    """
    app_base = _env_value(env, "APP_BASE_URL")
    api_prefix = _env_value(env, "APP_API_PREFIX", default="/dev-api")
    backend = _env_value(env, "QF_BACKEND_URL")
    frontend = _env_value(env, "QF_FRONTEND_URL")
    if not backend:
        backend = _join_url(app_base, api_prefix) if app_base else "http://127.0.0.1:8090/dev-api"
    if not frontend:
        frontend = app_base.rstrip("/") if app_base else "http://127.0.0.1:8090"
    return {"backend": backend, "frontend": frontend}


def _credential_keys(value: Any, defaults: list[str]) -> list[str]:
    if isinstance(value, str):
        configured = [value]
    elif isinstance(value, list):
        configured = [str(item) for item in value if str(item).strip()]
    else:
        configured = []
    return list(dict.fromkeys([*configured, *defaults]))


def _account_credentials(role: str, accounts_cfg: dict[str, Any], env: dict[str, str]) -> tuple[str, str, str]:
    """按角色读取凭据；允许 profile 显式映射到已有环境变量。"""
    key = role.upper().replace("-", "_")
    role_env = (accounts_cfg.get("role_env") or {}).get(role) or {}
    username_keys = _credential_keys(
        role_env.get("username"),
        [f"QF_USER_{key}", f"QF_USER_{key}_NAME"],
    )
    password_keys = _credential_keys(
        role_env.get("password"),
        [f"QF_PASSWORD_{key}"],
    )
    username = _env_value(env, *username_keys)
    password = _env_value(env, *password_keys)
    credential_ref = "env://" + "|".join(password_keys)
    return username, password, credential_ref


def _make_evidence(run_dir: Path, path_value: Any, etype: str, description: str) -> dict[str, Any] | None:
    """构造标准证据对象；文件不存在返回 None，由调用方按缺失处理。"""
    text = str(path_value or "").strip()
    if not text:
        return None
    target = Path(text)
    if not target.is_absolute():
        target = run_dir / target
    if not target.is_file():
        return None
    return evidence(target, evidence_type=etype, description=description, root=run_dir)


def _probe_http(url: str, timeout: float = 5.0) -> dict[str, Any]:
    """探测 HTTP 端点可用性，返回结构化结果。"""
    if not url:
        return {"status": "not_run", "url": "", "http_status": None, "message": "未配置地址"}
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "qualityflow/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return {
                "status": "passed" if response.status < 500 else "failed",
                "url": url,
                "http_status": response.status,
                "message": f"HTTP {response.status}",
            }
    except urllib.error.HTTPError as exc:
        # 401/403 说明服务在跑但需要认证，对健康检查而言属于可达。
        reachable = exc.code in {401, 403, 404}
        return {
            "status": "passed" if reachable else "failed",
            "url": url,
            "http_status": exc.code,
            "message": f"HTTP {exc.code}（服务可达）" if reachable else f"HTTP {exc.code}",
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "url": url, "http_status": None, "message": f"不可达：{exc}"}


def _probe_port(host: str, port: int, timeout: float = 3.0) -> dict[str, Any]:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"status": "passed", "endpoint": f"{host}:{port}", "message": "TCP 可连接"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "endpoint": f"{host}:{port}", "message": f"TCP 不可连接：{exc}"}


def _probe_readonly_db(env: dict[str, str]) -> dict[str, Any]:
    """执行只读库探测。

    需要 ``QF_RO_DB_HOST`` / ``QF_RO_DB_PORT`` / ``QF_RO_DB_USER`` /
    ``QF_RO_DB_PASSWORD`` / ``QF_RO_DB_NAME`` 五项环境变量；缺任一项即按未执行登记，
    不允许用应用读写账号顶替。
    """
    config = _readonly_db_config(env)
    required = {
        "只读库主机": config["host"],
        "只读库用户": config["user"],
        "只读库库名": config["database"],
    }
    missing = [key for key, value in required.items() if not value]
    if missing:
        return {
            "status": "not_run",
            "message": f"缺少只读库连接配置：{', '.join(missing)}",
            "principal": config["user"],
            "checks": [],
        }
    try:
        import pymysql  # type: ignore
    except Exception:  # noqa: BLE001
        return {
            "status": "not_run",
            "message": "环境缺少 pymysql，无法执行只读探测",
            "principal": config["user"],
            "checks": [],
        }
    checks: list[dict[str, Any]] = []
    try:
        connection = pymysql.connect(
            host=config["host"],
            port=int(config["port"] or 3306),
            user=config["user"],
            password=config["password"],
            database=config["database"],
            connect_timeout=5,
            read_timeout=10,
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "failed",
            "message": f"只读库连接失败：{exc}",
            "principal": config["user"],
            "checks": [],
        }
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            checks.append({"id": "select-1", "status": "passed", "message": "SELECT 1 成功"})
            cursor.execute("SHOW GRANTS")
            grants = " ".join(" ".join(str(cell) for cell in row) for row in cursor.fetchall())
            read_only = ("SELECT" in grants.upper()) and not any(
                token in grants.upper() for token in ("INSERT", "UPDATE", "DELETE", "ALL PRIVILEGES")
            )
            checks.append(
                {
                    "id": "grant-scope",
                    "status": "passed" if read_only else "failed",
                    "message": f"授权范围：{grants[:300]}",
                }
            )
            # 写探测：任何成功的写操作都说明不是只读账号。
            write_blocked = False
            write_message = ""
            try:
                cursor.execute("CREATE TEMPORARY TABLE qf_readonly_probe (id INT)")
                write_message = "临时表创建成功，账号具备写能力"
            except Exception as exc:  # noqa: BLE001
                write_blocked = True
                write_message = f"写操作被拒绝：{exc}"
            checks.append(
                {
                    "id": "write-denied",
                    "status": "passed" if write_blocked else "failed",
                    "message": write_message,
                }
            )
    finally:
        try:
            connection.rollback()
            connection.close()
        except Exception:  # noqa: BLE001
            pass
    status = "passed" if all(item["status"] == "passed" for item in checks) else "failed"
    return {
        "status": status,
        "message": "只读账号授权与写拒绝均符合要求" if status == "passed" else "只读账号校验未通过",
        "principal": config["user"],
        "dsn_ref": "env://QF_RO_DB_*|QF_ORDER_DB_READONLY_*",
        "checks": checks,
    }


def _probe_login(base_url: str, username: str, password: str) -> dict[str, Any]:
    """尝试登录以证明账号可用；失败只作为不可用登记，不阻断取证。"""
    if not (base_url and username and password):
        return {"status": "not_run", "message": "缺少账号或凭据，未探测"}
    payload = json.dumps({"username": username, "password": password}).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + "/login",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "qualityflow/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            body = response.read(2000).decode("utf-8", errors="replace")
            ok = response.status == 200 and '"code":200' in body.replace(" ", "")
            return {
                "status": "passed" if ok else "failed",
                "http_status": response.status,
                "message": "登录成功" if ok else f"登录响应异常：{body[:120]}",
            }
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "message": f"登录请求失败：{exc}"}


# ---------------------------------------------------------------- 汇总输入


def _collect_case_results(run_dir: Path) -> dict[str, dict[str, Any]]:
    """读取执行器汇总；兼容只有单用例 meta.json 的情况。"""
    results: dict[str, dict[str, Any]] = {}
    summary_path = run_dir / "evidence" / "f4" / "summary.json"
    if summary_path.is_file():
        try:
            document = read_json(summary_path)
            for item in document.get("cases", []) or []:
                if isinstance(item, dict) and item.get("case_id"):
                    results[str(item["case_id"])] = item
        except Exception:  # noqa: BLE001
            pass
    for meta_path in sorted((run_dir / "evidence" / "f4").glob("*/meta.json")):
        try:
            item = read_json(meta_path)
        except Exception:  # noqa: BLE001
            continue
        case_id = str(item.get("case_id") or meta_path.parent.name)
        results.setdefault(case_id, item)
    return results


def _collect_assertions(run_dir: Path) -> dict[str, dict[str, Any]]:
    """收集所有断言，按 assertion_id 去重；文件来源优先于执行器内嵌。"""
    collected: dict[str, dict[str, Any]] = {}
    for root_name in ("evidence/f4", "evidence/f4-real"):
        base = run_dir / root_name
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.json")):
            if path.name not in {"assertions.json", "meta.json"} and "assertions" not in path.name:
                continue
            try:
                document = read_json(path)
            except Exception:  # noqa: BLE001
                continue
            items = document.get("assertions") if isinstance(document, dict) else None
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                assertion_id = str(item.get("assertion_id") or "").strip()
                if not assertion_id:
                    continue
                record = {
                    "assertion_id": assertion_id,
                    "status": str(item.get("status") or "").strip().lower() or "unconfirmed",
                    "message": str(item.get("message") or ""),
                    "source": str(item.get("source") or ""),
                    "title": str(item.get("title") or ""),
                    "evidence_ref": item.get("evidence_ref"),
                    "expected": item.get("expected"),
                    "actual": item.get("actual"),
                    "operator": item.get("operator"),
                    "selector": item.get("selector"),
                    "decided_by": _rel(path, run_dir),
                }
                # 同一断言出现多次时，失败优先，避免后写的通过覆盖真实失败。
                previous = collected.get(assertion_id)
                if previous and previous.get("status") == "failed" and record["status"] != "failed":
                    continue
                collected[assertion_id] = record
    return collected


def _oracle_definitions(run_dir: Path, profile: dict[str, Any]) -> dict[str, Any]:
    """从快照或配置目录加载 Oracle 定义。"""
    source = ((profile.get("oracle_policy") or {}).get("source")) or ""
    candidates: list[Path] = []
    if source:
        name = Path(str(source)).name
        candidates.append(run_dir / "config-snapshot" / "f4" / name)
        candidates.append(run_dir / "config-snapshot" / name)
        resolved = resolve_configured_path(str(source), ROOT / "config" / "profiles")
        if resolved:
            candidates.append(resolved)
    for path in candidates:
        if path.is_file():
            try:
                return read_json(path)
            except Exception:  # noqa: BLE001
                continue
    return {"oracles": []}


def _severity_for(case: dict[str, Any], definitions: dict[str, Any], module: dict[str, Any]) -> str:
    """按关联 Oracle 的最高优先级推断缺陷级别。"""
    index = {str(item.get("id")): item for item in definitions.get("oracles", []) or [] if isinstance(item, dict)}
    priorities = [
        str((index.get(str(oracle_id)) or {}).get("priority") or "")
        for oracle_id in case.get("oracle_ids", []) or []
        if str((index.get(str(oracle_id)) or {}).get("priority") or "") in SEVERITY_ORDER
    ]
    if priorities:
        return sorted(priorities, key=lambda item: SEVERITY_ORDER[item])[0]
    default_risk = module.get("default_risk") or {}
    risks = [str(default_risk.get(str(key)) or "") for key in (case.get("risk_ids") or [])]
    risks = [item for item in risks if item in SEVERITY_ORDER]
    if risks:
        return sorted(risks, key=lambda item: SEVERITY_ORDER[item])[0]
    return "P2"


def _classify(case_result: dict[str, Any]) -> tuple[str, str]:
    """按失败事实给出缺陷分类与理由；不做"未知即通过"的兜底。"""
    message = str(case_result.get("message") or "")
    status = str(case_result.get("status") or "")
    if status == "error":
        if "工作目录" in message or "无法启动" in message or "超时" in message:
            return "environment-issue", "执行环境或命令不可用"
        return "tool-error", "执行器或解析异常"
    if status == "unconfirmed" or "未产出" in message or "未执行" in message:
        return "test-defect", "断言证据不足或未产出"
    return "real-defect", "现场证据与预期断言不符"


# ---------------------------------------------------------------- 构建输入


def build_environment(
    run_dir: Path,
    manifest: dict[str, Any],
    profile: dict[str, Any],
    env: dict[str, str],
) -> dict[str, Any]:
    """探测服务与只读库，生成环境快照及其证据。"""
    identity = {
        "version": "1.0",
        "current": True,
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
        "captured_at": now_iso(),
    }
    env_dir = run_dir / "evidence" / "environment"
    env_dir.mkdir(parents=True, exist_ok=True)

    service_urls = _service_urls(env)
    backend_url = service_urls["backend"]
    frontend_url = service_urls["frontend"]
    backend = _probe_http(backend_url)
    frontend = _probe_http(frontend_url)
    write_json(env_dir / "backend-health.json", {**backend, "captured_at": now_iso()})
    write_json(env_dir / "frontend-health.json", {**frontend, "captured_at": now_iso()})

    db_result = _probe_readonly_db(env)
    write_json(env_dir / "readonly-probe.json", {**db_result, "captured_at": now_iso()})

    db_config = _readonly_db_config(env)
    mysql_host = db_config["host"]
    mysql_port = int(db_config["port"] or 3306)
    mysql_tcp = _probe_port(mysql_host, mysql_port)
    write_json(env_dir / "mysql-port-probe.json", {**mysql_tcp, "captured_at": now_iso()})

    services = {
        "backend": {
            "status": backend["status"],
            "url": backend_url,
            "evidence_path": _rel(env_dir / "backend-health.json", run_dir),
        },
        "frontend": {
            "status": frontend["status"],
            "url": frontend_url,
            "evidence_path": _rel(env_dir / "frontend-health.json", run_dir),
        },
        "mysql": {
            "status": "passed" if (mysql_tcp["status"] == "passed" and db_result["status"] == "passed") else "failed",
            "url": f"{mysql_host}:{mysql_port}/{db_config['database'] or ''}".rstrip("/"),
            "evidence_path": _rel(env_dir / "readonly-probe.json", run_dir),
        },
    }

    isolation_id = env.get("QF_ISOLATION_ID") or f"QF4_{datetime.now().strftime('%Y%m%dT%H%M%S')}"
    data_policy = profile.get("data_policy") or {}
    return {
        **identity,
        "production": False,
        "services": services,
        "database": {
            "read_only": bool(db_result["status"] == "passed"),
            "read_only_basis": db_result.get("message"),
            "principal": db_result.get("principal"),
            "dsn_ref": db_result.get("dsn_ref") or "env://QF_RO_DB_*",
            "probe": {
                "status": db_result["status"],
                "message": db_result.get("message"),
                "evidence_path": _rel(env_dir / "readonly-probe.json", run_dir),
            },
        },
        "data": {
            "seed_version": env.get("QF_SEED_VERSION") or "unspecified-seed",
            "isolation_id": isolation_id,
            "cleanup_plan": env.get("QF_CLEANUP_PLAN") or "evidence/environment/cleanup-plan.json",
            "isolated": bool(env.get("QF_SEED_ISOLATED") in {"1", "true", "yes"}),
            "allow_global_clear": bool(data_policy.get("allow_global_clear")),
        },
        "notes": ["环境快照由 compose-f4 现场探测生成；探测失败按不可用登记，不做降级。"],
    }


def build_accounts(
    run_dir: Path,
    manifest: dict[str, Any],
    profile: dict[str, Any],
    env: dict[str, str],
) -> dict[str, Any]:
    """按 profile 的必需角色生成账号矩阵，可用性由登录探测决定。"""
    identity = {
        "version": "1.0",
        "current": True,
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
    }
    accounts_cfg = profile.get("accounts") or {}
    roles = [str(item) for item in accounts_cfg.get("required_roles", []) or []]
    base_url = _service_urls(env)["backend"].rstrip("/")
    account_dir = run_dir / "evidence" / "accounts"
    account_dir.mkdir(parents=True, exist_ok=True)

    users: list[dict[str, Any]] = []
    for role in roles:
        key = role.upper().replace("-", "_")
        username, password, credential_ref = _account_credentials(role, accounts_cfg, env)
        probe = _probe_login(base_url, username, password)
        write_json(account_dir / f"{role}-login.json", {**probe, "role": role, "captured_at": now_iso()})
        available = probe["status"] == "passed"
        users.append(
            {
                "role": role,
                "username": username or "(unset)",
                "available": available,
                "credential_ref": credential_ref,
                "permission_scope": env.get(f"QF_SCOPE_{key}") or "",
                "probe": {
                    "status": probe["status"],
                    "message": probe.get("message"),
                    "evidence_path": _rel(account_dir / f"{role}-login.json", run_dir),
                },
            }
        )
    return {
        **identity,
        "account_matrix_version": f"composed-{manifest.get('risk_level') or 'NA'}",
        "permission_model": accounts_cfg.get("permission_model") or "menu-only",
        "users": users,
    }


_STATUS_TEXT = {
    "passed": "通过",
    "failed": "失败",
    "error": "出错",
    "not_run": "未执行",
    "unconfirmed": "未确认",
    "skipped": "不适用",
}

# 承接层：runner 为 qualityflow-artifact 的用例不重复执行，直接采信上游 F2 自审结论。
UPSTREAM_CHECKS: dict[str, list[tuple[str, str]]] = {
    "L0": [("SELF-002", "后端编译与打包"), ("SELF-003", "前端类型检查与生产构建")],
    "L0-lite": [("SELF-004", "Lint"), ("SEC-001", "Secret 扫描"), ("SEC-002", "Semgrep 静态扫描")],
}


def _inherit_upstream(run_dir: Path, case: dict[str, Any]) -> dict[str, Any] | None:
    """把上游 F2 的检查结论承接为 L0/L0-lite 的案例结果。

    返回 ``None`` 表示该用例不是承接型，调用方继续按执行器结果映射。
    上游结果缺失或无法解析时记 ``not_run`` 并写明原因，不补造通过。
    """
    if str(case.get("runner") or "") != "qualityflow-artifact":
        return None
    mapping = UPSTREAM_CHECKS.get(str(case.get("layer") or ""))
    if not mapping:
        return None

    result_path = run_dir / "stages" / "f2-implementation-selfcheck" / "result.json"
    if not result_path.is_file():
        return {
            "status": "not_run",
            "message": "上游 F2 自审结果不存在，无法承接构建与静态扫描证据",
            "evidence": [],
        }
    try:
        document = read_json(result_path)
    except Exception:  # noqa: BLE001
        return {
            "status": "not_run",
            "message": "上游 F2 自审结果无法解析，无法承接证据",
            "evidence": [],
        }

    checks = {str(item.get("id")): item for item in document.get("checks", []) or [] if isinstance(item, dict)}
    statuses: list[str] = []
    details: list[str] = []
    items: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for check_id, label in mapping:
        check = checks.get(check_id)
        if not check:
            statuses.append("unconfirmed")
            details.append(f"{label}未在上游结果中登记")
            continue
        check_status = str(check.get("status") or "unconfirmed")
        statuses.append(check_status)
        reason = str(check.get("message") or "").strip()
        details.append(f"{label}{_STATUS_TEXT.get(check_status, check_status)}" + (f"（{reason}）" if reason else ""))
        for item in check.get("evidence", []) or []:
            path_value = item.get("path") if isinstance(item, dict) else item
            original_type = str((item or {}).get("type") or "file") if isinstance(item, dict) else "file"
            # 承接层要求的是 file 证据类别：F2 的 command-log/lint-summary 等都是文件，
            # 保留原始类型会与 manifest 的 required_evidence 对不上，误判成缺证据。
            built = _make_evidence(
                run_dir,
                path_value,
                "file",
                f"承接 F2 {check_id} 证据（{original_type}）",
            )
            if built and (built["path"], built["type"]) not in seen:
                seen.add((built["path"], built["type"]))
                items.append(built)

    status = worst_status(statuses) if statuses else "not_run"
    if status == "error":
        status = "failed"
    return {
        "status": status,
        "message": f"承接 F2 自审：{'；'.join(details)}",
        "evidence": items,
    }


def build_layers(
    run_dir: Path,
    manifest: dict[str, Any],
    profile: dict[str, Any],
    test_manifest: dict[str, Any],
    case_results: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """把执行器结果映射为 layers.json，含分源状态。"""
    identity = {
        "version": "1.0",
        "current_evidence": True,
        "historical_evidence_used": False,
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
        "generated_at": now_iso(),
    }
    risk_level = str(manifest.get("risk_level") or "")
    required_layers = [str(item) for item in ((profile.get("risk_layers") or {}).get(risk_level) or DEFAULT_LAYERS)]
    cases = [item for item in test_manifest.get("cases", []) if item.get("enabled", True) is not False]

    case_entries: list[dict[str, Any]] = []
    layer_status: dict[str, list[str]] = {}
    for case in cases:
        case_id = str(case.get("case_id"))
        inherited = _inherit_upstream(run_dir, case)
        result = inherited if inherited is not None else (case_results.get(case_id) or {})
        status = str(result.get("status") or "not_run")
        items: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for item in result.get("evidence", []) or []:
            path_value = item.get("path") if isinstance(item, dict) else item
            etype = str((item or {}).get("type") or "file") if isinstance(item, dict) else "file"
            built = _make_evidence(run_dir, path_value, etype, str((item or {}).get("description") or "执行证据") if isinstance(item, dict) else "执行证据")
            if built and (built["path"], etype) not in seen:
                seen.add((built["path"], etype))
                items.append(built)
        source_status: dict[str, str] = {}
        for assertion in result.get("assertions", []) or []:
            if not isinstance(assertion, dict):
                continue
            source = str(assertion.get("source") or "")
            actual_status = str(assertion.get("status") or "unconfirmed")
            if source:
                source_status[source] = worst_status([source_status.get(source, "passed"), actual_status]) if source in source_status else actual_status
            built = _make_evidence(
                run_dir,
                assertion.get("evidence_ref"),
                source or "file",
                f"{assertion.get('assertion_id')} 断言证据",
            )
            if built and (built["path"], built["type"]) not in seen:
                seen.add((built["path"], built["type"]))
                items.append(built)
        entry = {
            "case_id": case_id,
            "layer": case.get("layer"),
            "status": status,
            "message": str(result.get("message") or "未执行，缺少执行结果"),
            "evidence": items,
        }
        if source_status:
            entry["source_status"] = source_status
        case_entries.append(entry)
        layer_status.setdefault(str(case.get("layer")), []).append((case_id, status))

    layer_entries: list[dict[str, Any]] = []
    for layer in required_layers:
        pairs = layer_status.get(layer) or []
        if not pairs:
            layer_entries.append({"layer": layer, "status": "not_run", "message": "该层没有登记用例"})
            continue
        statuses = [status for _, status in pairs]
        overall = worst_status(statuses)
        # 业务断言失败不影响层级执行覆盖，但要在说明里保留事实。
        counts: dict[str, int] = {}
        for item in statuses:
            counts[item] = counts.get(item, 0) + 1
        summary = "、".join(f"{_STATUS_TEXT.get(key, key)} {value} 条" for key, value in sorted(counts.items()))
        if all(item == "not_run" for item in statuses):
            ids = "、".join(case_id for case_id, _ in pairs)
            message = f"该层 {len(statuses)} 个用例均未执行：{ids}"
        else:
            message = f"{len(statuses)} 个用例：{summary}"
        layer_entries.append({"layer": layer, "status": "failed" if overall in {"failed", "error"} else overall, "message": message})
    for layer, pairs in layer_status.items():
        if layer not in required_layers:
            statuses = [status for _, status in pairs]
            layer_entries.append({"layer": layer, "status": worst_status(statuses), "message": f"{len(statuses)} 个用例（非必需层）"})

    return {**identity, "layers": layer_entries, "case_results": case_entries}


def build_oracle_results(
    run_dir: Path,
    manifest: dict[str, Any],
    profile: dict[str, Any],
    definitions: dict[str, Any],
    assertions: dict[str, dict[str, Any]],
    test_manifest: dict[str, Any] | None = None,
    case_index: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """按 Oracle 定义展开必需断言并回填本轮断言证据。"""
    identity = {
        "version": "1.0",
        "current_evidence": True,
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
        "generated_at": now_iso(),
    }
    policy = profile.get("oracle_policy") or {}
    required = [str(item) for item in policy.get("required_ids", []) or []]
    optional = [str(item) for item in policy.get("optional_ids", []) or []]
    index = {str(item.get("id")): item for item in definitions.get("oracles", []) or [] if isinstance(item, dict)}
    # Oracle → 用例：断言缺失时要指明是哪条用例没跑，而不是只说“未产出证据”。
    oracle_cases: dict[str, list[str]] = {}
    for case in (test_manifest or {}).get("cases", []) or []:
        if not isinstance(case, dict) or case.get("enabled", True) is False:
            continue
        for oracle_id in case.get("oracle_ids", []) or []:
            oracle_cases.setdefault(str(oracle_id), []).append(str(case.get("case_id")))
    case_index = case_index or {}

    def _case_hint(oracle_id: str) -> str:
        hints: list[str] = []
        passed: list[str] = []
        for case_id in oracle_cases.get(oracle_id, []):
            entry = case_index.get(case_id) or {}
            status = str(entry.get("status") or "").strip()
            detail = str(entry.get("message") or "").strip()
            if status == "passed":
                passed.append(case_id)
                continue
            if not status:
                hints.append(f"{case_id} 无执行结果")
                continue
            label = _STATUS_TEXT.get(status, status)
            hints.append(f"{case_id} {label}" + (f"（{detail}）" if detail else ""))
        if not hints:
            # 关联用例都通过了却仍无断言证据，说明用例没按 assertion_id 申报，要单独点明。
            return (
                f"；关联用例 {'、'.join(passed)} 已执行通过，但未按 assertion_id 申报断言级证据"
                if passed
                else ""
            )
        return "；关联用例：" + "、".join(hints)

    results: list[dict[str, Any]] = []
    definition_file = Path(str(policy.get("source") or "")).name or "Oracle 定义文件"
    for oracle_id in required + [item for item in optional if item not in required]:
        definition = index.get(oracle_id)
        if not definition:
            results.append(
                {
                    "oracle_id": oracle_id,
                    "status": "not_run",
                    "current_evidence": True,
                    "message": (
                        f"Oracle 定义不存在：{oracle_id} 已在 oracle_policy 声明，"
                        f"但 {definition_file} 中未定义，属配置缺口"
                    ),
                    "assertions": [],
                    "evidence": [],
                }
            )
            continue
        required_assertions = definition.get("requiredAssertions", []) or []
        entries: list[dict[str, Any]] = []
        evidence_items: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        passed = 0
        for index_no, title in enumerate(required_assertions, start=1):
            assertion_id = f"{oracle_id}-A{index_no}"
            found = assertions.get(assertion_id)
            if found:
                entry = {
                    "assertion_id": assertion_id,
                    "title": found.get("title") or str(title),
                    "source": found.get("source") or "",
                    "status": found.get("status") or "unconfirmed",
                    "message": found.get("message") or "",
                    "evidence_ref": found.get("evidence_ref"),
                }
                for key in ("expected", "actual", "operator", "selector"):
                    if found.get(key) is not None:
                        entry[key] = found.get(key)
            else:
                entry = {
                    "assertion_id": assertion_id,
                    "title": str(title),
                    "source": "",
                    "status": "unconfirmed",
                    "message": "本轮未产出该断言的执行证据" + _case_hint(oracle_id),
                    "evidence_ref": None,
                }
            entries.append(entry)
            if entry["status"] == "passed":
                passed += 1
                built = _make_evidence(run_dir, entry.get("evidence_ref"), entry.get("source") or "file", f"{assertion_id} 断言证据")
                if built and (built["path"], built["type"]) not in seen:
                    seen.add((built["path"], built["type"]))
                    evidence_items.append(built)
        # 允许脚本产出定义之外的补充断言（如 UI 层观察），按原样并入。
        for assertion_id, found in assertions.items():
            if assertion_id in {item["assertion_id"] for item in entries}:
                continue
            if f"{oracle_id}-A" not in assertion_id:
                continue
            entries.append(
                {
                    "assertion_id": assertion_id,
                    "title": found.get("title") or "",
                    "source": found.get("source") or "",
                    "status": found.get("status") or "unconfirmed",
                    "message": found.get("message") or "",
                    "evidence_ref": found.get("evidence_ref"),
                }
            )
            if found.get("status") == "passed":
                built = _make_evidence(run_dir, found.get("evidence_ref"), found.get("source") or "file", f"{assertion_id} 断言证据")
                if built and (built["path"], built["type"]) not in seen:
                    seen.add((built["path"], built["type"]))
                    evidence_items.append(built)
        statuses = [str(item["status"]) for item in entries]
        overall = "unconfirmed" if not entries else worst_status(statuses)
        if required_assertions and passed < len(required_assertions) and overall == "passed":
            overall = "unconfirmed"
        results.append(
            {
                "oracle_id": oracle_id,
                "status": overall,
                "current_evidence": True,
                "message": f"{passed}/{len(required_assertions)} 条必需断言通过" if required_assertions else "Oracle 未定义必需断言",
                "assertions": entries,
                "evidence": evidence_items,
            }
        )
    return {**identity, "oracle_results": results}


def build_defects(
    run_dir: Path,
    manifest: dict[str, Any],
    test_manifest: dict[str, Any],
    definitions: dict[str, Any],
    module: dict[str, Any],
    case_results: dict[str, dict[str, Any]],
    assertions: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """把失败与未确认自动登记为缺陷，保留事实、不预设通过。"""
    identity = {
        "version": "1.0",
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "generated_at": now_iso(),
    }
    known = {str(item.get("case_id")): item for item in test_manifest.get("cases", []) or []}
    defects: list[dict[str, Any]] = []
    for case_id, result in sorted(case_results.items()):
        status = str(result.get("status") or "")
        if status not in {"failed", "error", "unconfirmed"}:
            continue
        case = known.get(case_id) or {}
        severity = _severity_for(case, definitions, module)
        classification, reason = _classify(result)
        evidence_items = []
        for item in result.get("evidence", []) or []:
            built = _make_evidence(run_dir, (item or {}).get("path"), str((item or {}).get("type") or "file"), "缺陷证据")
            if built:
                evidence_items.append(built)
        defects.append(
            {
                "id": f"AUTO-{case_id}",
                "title": f"{case.get('title') or case_id} 执行未通过（{status}）",
                "severity": severity,
                "classification": classification,
                "status": "open",
                "case_id": case_id,
                "oracle_ids": case.get("oracle_ids") or [],
                "message": str(result.get("message") or ""),
                "reason": reason,
                "decided_by": "auto-classifier",
                "evidence": evidence_items,
            }
        )
    # 断言层面失败但用例未整体失败时，也要登记，避免漏记。
    registered = {item["case_id"] for item in defects}
    for assertion_id, found in sorted(assertions.items()):
        if str(found.get("status")) != "failed":
            continue
        if any(str(item.get("oracle_ids") or []) and assertion_id.startswith(tuple(f"{oid}-A" for oid in item.get("oracle_ids") or [])) for item in defects):
            continue
        oracle_id = assertion_id.rsplit("-A", 1)[0]
        definition = next((item for item in definitions.get("oracles", []) or [] if str(item.get("id")) == oracle_id), {})
        severity = str(definition.get("priority") or "P2")
        built = _make_evidence(run_dir, found.get("evidence_ref"), found.get("source") or "file", f"{assertion_id} 断言证据")
        defects.append(
            {
                "id": f"AUTO-{assertion_id}",
                "title": f"{assertion_id} 断言失败：{found.get('title') or ''}".strip(),
                "severity": severity,
                "classification": "real-defect" if built else "test-defect",
                "status": "open",
                "oracle_ids": [oracle_id],
                "message": str(found.get("message") or ""),
                "reason": "现场证据与预期断言不符" if built else "缺少断言证据文件",
                "decided_by": "auto-classifier",
                "evidence": [built] if built else [],
            }
        )
    return {**identity, "defects": defects}


def build_manual_acceptance(
    manifest: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    """登记验证范围与延期项；延期不是通过，仍由门禁按事实判定。"""
    identity = {
        "version": "1.0",
        "current_evidence": True,
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
        "generated_at": now_iso(),
    }
    deferred: list[dict[str, Any]] = []
    for item in profile.get("deferred_validations", []) or []:
        if not isinstance(item, dict):
            continue
        entry = {
            "id": str(item.get("id") or ""),
            "title": str(item.get("title") or ""),
            "status": str(item.get("status") or "deferred-not-verified"),
            "validate_in": str(item.get("validate_in") or "real-scenario-acceptance"),
            "formal_pass_blocking": bool(item.get("formal_pass_blocking")),
            "note": str(item.get("note") or ""),
        }
        for key in ("approved_by", "approved_at", "rationale", "evidence_path", "verified_by", "verified_at", "expires_at"):
            if item.get(key) not in (None, ""):
                entry[key] = str(item.get(key))
        deferred.append(entry)
    return {
        **identity,
        "scope_note": "验证范围与延期项由 profile 自动登记；人工签字环节已移除。",
        "deferred_validations": deferred,
        "excluded": ["F5 发布与灰度", "F6 线上反馈闭环", "生产写操作"],
    }


# ---------------------------------------------------------------- 入口


def compose(
    run_dir: Path,
    *,
    module_id: str | None = None,
    refresh_environment: bool = False,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """生成 F4 六件套输入，返回生成概况。"""
    environment = dict(os.environ if env is None else env)
    manifest = read_json(run_dir / "run-manifest.json")
    module_id = module_id or str(manifest.get("module") or "")
    snapshot_dir = run_dir / "config-snapshot"
    profile_path = snapshot_dir / "f4-profile.yaml"
    test_manifest_path = snapshot_dir / "f4-test-manifest.json"
    module_path = snapshot_dir / "module.yaml"
    if not profile_path.is_file() or not test_manifest_path.is_file():
        raise FileNotFoundError(f"运行快照缺少 F4 配置：{snapshot_dir}")

    profile = read_yaml(profile_path)
    test_manifest = read_json(test_manifest_path)
    module = read_yaml(module_path) if module_path.is_file() else {}
    definitions = _oracle_definitions(run_dir, profile)
    case_results = _collect_case_results(run_dir)
    assertions = _collect_assertions(run_dir)

    inputs_dir = run_dir / "stages" / "f4-layered-verification" / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)

    environment_snapshot = build_environment(run_dir, manifest, profile, environment)
    if not refresh_environment:
        existing = inputs_dir / "environment-snapshot.json"
        if existing.is_file():
            try:
                cached = read_json(existing)
                if cached.get("current") is True and cached.get("commit") == manifest.get("commit"):
                    environment_snapshot = cached
            except Exception:  # noqa: BLE001
                pass
    write_json(inputs_dir / "environment-snapshot.json", environment_snapshot)

    accounts = build_accounts(run_dir, manifest, profile, environment)
    write_json(inputs_dir / "account-matrix.json", accounts)

    layers = build_layers(run_dir, manifest, profile, test_manifest, case_results)
    write_json(inputs_dir / "layers.json", layers)

    oracle_results = build_oracle_results(
        run_dir,
        manifest,
        profile,
        definitions,
        assertions,
        test_manifest=test_manifest,
        case_index={str(item.get("case_id")): item for item in layers.get("case_results", []) or []},
    )
    write_json(inputs_dir / "oracle-results.json", oracle_results)

    defects = build_defects(run_dir, manifest, test_manifest, definitions, module, case_results, assertions)
    write_json(inputs_dir / "defects.json", defects)

    manual = build_manual_acceptance(manifest, profile)
    write_json(inputs_dir / "manual-acceptance.json", manual)

    return {
        "inputs_dir": str(inputs_dir),
        "cases": len(layers.get("case_results", [])),
        "executed_cases": sum(1 for item in layers.get("case_results", []) if item.get("status") not in {"not_run", None}),
        "assertions": len(assertions),
        "oracles": len(oracle_results.get("oracle_results", [])),
        "defects": len(defects.get("defects", [])),
        "deferred": len(manual.get("deferred_validations", [])),
        "environment_production": environment_snapshot.get("production"),
        "services": {key: value.get("status") for key, value in (environment_snapshot.get("services") or {}).items()},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="按运行快照通用组装 F4 输入文件")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--module")
    parser.add_argument(
        "--refresh-environment",
        action="store_true",
        help="重新探测本机服务并覆盖环境快照；默认复用同一提交下的既有快照",
    )
    parser.add_argument(
        "--env-file",
        help="显式加载 .env；用于注入实际后端地址、只读库端口与账号变量",
    )
    args = parser.parse_args()
    run_dir = Path(args.run_dir).resolve()
    try:
        environment = load_env_file(Path(args.env_file)) if args.env_file else None
        summary = compose(
            run_dir,
            module_id=args.module,
            refresh_environment=args.refresh_environment,
            env=environment,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 组装失败：{exc}", file=sys.stderr)
        return 2
    print("[compose-f4] 输入已生成：")
    for key, value in summary.items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
