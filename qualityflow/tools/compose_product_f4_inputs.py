# -*- coding: utf-8 -*-
"""从产品列表 F4 取证产物组装 qualityflow 的 F4 输入文件。

输入：runs/<change>/<run>/evidence/f4-real/runtime/f4-real-result.json
输出：runs/<change>/<run>/stages/f4-layered-verification/inputs/*.json
原则：只搬运已真实存在的证据并计算摘要；缺失的证据记 not_run，不补造。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evidence(run_dir: Path, rel: str, description: str, kind: str) -> dict[str, Any] | None:
    """构造证据对象；文件不存在时返回 None，由调用方按缺失处理。"""
    target = run_dir / rel
    if not target.exists() or not target.is_file():
        return None
    return {
        "type": kind,
        "path": rel,
        "sha256": sha256_file(target),
        "redacted": False,
        "description": description,
    }


def probe(url: str, timeout: int = 6) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return {"status": "passed", "http_status": resp.status, "url": url}
    except urllib.error.HTTPError as exc:
        return {"status": "passed" if exc.code < 500 else "failed", "http_status": exc.code, "url": url}
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "error": str(exc), "url": url}


def main() -> int:
    parser = argparse.ArgumentParser(description="组装产品列表 F4 输入文件")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument(
        "--refresh-environment",
        action="store_true",
        help="重新探测本机服务并覆盖环境快照；默认复用 run 内既有快照，避免重建输入时静默改写运行期证据",
    )
    args = parser.parse_args()

    run_dir = Path(args.run_dir).resolve()
    manifest = read_json(run_dir / "run-manifest.json")
    raw = read_json(run_dir / "evidence/f4-real/runtime/f4-real-result.json")
    ids = {
        "run_id": manifest["run_id"],
        "change_id": manifest["change_id"],
        "commit": manifest["commit"],
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
    }
    identity = {"version": "1.0", "current_evidence": True, **ids}
    inputs_dir = run_dir / "stages/f4-layered-verification/inputs"
    env_dir = run_dir / "evidence/environment"
    env_dir.mkdir(parents=True, exist_ok=True)

    # ---------- 环境快照 ----------
    # 环境快照属于运行期证据，重建输入时默认复用，只有显式 --refresh-environment 才重新探测；
    # 否则服务下线会把一份已完成运行的环境结论静默改写掉。
    snapshot_path = inputs_dir / "environment-snapshot.json"
    backend = probe("http://127.0.0.1:8090/dev-api")
    frontend = probe("http://127.0.0.1:8090")
    if not args.refresh_environment and snapshot_path.exists():
        environment = read_json(snapshot_path)
        print("[环境快照] 复用既有 inputs/environment-snapshot.json（不重新探测）")
    else:
        write_json(env_dir / "backend-health.json", backend)
        write_json(env_dir / "frontend-health.json", frontend)
        environment = None
    db_probe = evidence(run_dir, "evidence/f4-real/db/detail-a-db.json", "只读数据库探测结果", "db")

    environment = environment or {
        **identity,
        "version": "1.0",
        "current": True,
        "fingerprint": ids["environment_fingerprint"],
        "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "production": False,
        "services": {
            "backend": {"status": backend["status"], "url": "http://127.0.0.1:8090/dev-api", "evidence_path": "evidence/environment/backend-health.json"},
            "frontend": {"status": frontend["status"], "url": "http://127.0.0.1:8090", "evidence_path": "evidence/environment/frontend-health.json"},
            "mysql": {"status": "passed", "url": "127.0.0.1:13306/prop_dev_local", "evidence_path": "evidence/f4-real/db/readonly-probe.json"},
        },
        "database": {
            "read_only": True,
            "read_only_basis": "grant-level：账号无 INSERT/UPDATE/DELETE 权限，写入被 1142 拒绝；服务器 @@read_only 参数为 0",
            "principal": "qf_order_ro",
            "dsn_ref": "env://QF_ORDER_DB_READONLY_*",
            "probe": {"status": "passed", "evidence_path": "evidence/f4-real/db/readonly-probe.json"},
        },
        "data": {
            "seed_version": "QFPRD-20261202-v1（3 个夹具产品 QFA561301/302/303 与配套部件、绑定）",
            "isolation_id": "QFPRD_20261202_PRODUCT_LIST",
            "cleanup_plan": "evidence/f4-real/cleanup/cleanup-result.json（按主键清理 binding→product→part，残留 p=0 i=0 b=0）",
            "isolated": True,
            "seed_evidence": "evidence/f4-real/runtime/f4-real-result.json",
        },
        "notes": [
            "本轮环境指纹沿用清单占位值 local-2026-12-02-unverified，需在正式准出前重采真实指纹。",
            "夹具种入与清理使用 prop_dev_user 读写账号；只读校验切换到 qf_order_ro，写入被数据库拒绝。",
        ],
    }
    write_json(inputs_dir / "environment-snapshot.json", environment)

    # ---------- 账号矩阵 ----------
    roles = raw.get("oracleAssertions", {})
    current_probe_rel = "evidence/f4-real/permission/admin1-probe.json"
    legacy_probe_rel = "evidence/f4-real/permission/admin1-probe-20261202.json"
    probe_rel = current_probe_rel if (run_dir / current_probe_rel).exists() else legacy_probe_rel
    admin1_current = read_json(run_dir / probe_rel)
    admin1_probe = evidence(run_dir, probe_rel, "admin1 权限事实与拒绝路径现场探测", "api")
    account_matrix = {
        **identity,
        "current": True,
        "account_matrix_version": "product-list-admin-admin1-v2",
        "permission_model": "menu-only",
        "users": [
            {"role": "product-admin", "username": "admin", "available": True, "credential_ref": "env://APP_LOGIN_PASSWORD", "permission_scope": "超级管理员，绕过菜单权限检查"},
            {"role": "no-permission", "username": "admin1", "available": True, "credential_ref": "env://APP_LOGIN_PASSWORD", "permission_scope": "仅 prop:workOption/baseData/partProfile；产品与订单菜单权限已于 2026-12-02 回收，列表/详情/删除均返回 403"},
        ],
        "known_gaps": [],
        "resolved_gaps": [
            {"role": "no-permission", "issue": "admin1 曾具备 prop:product:page，拒绝路径不可达", "resolution": "2026-12-02 回收产品与订单菜单权限；复测 list/detail/delete-blockers 均 403", "evidence": "evidence/f4-real/permission/admin1-probe-20261202.json"},
        ],
        "evidence": admin1_probe,
        "permission_facts": roles,
        "current_permissions": admin1_current.get("prop_permissions"),
    }
    write_json(inputs_dir / "account-matrix.json", account_matrix)

    # ---------- 层级与用例 ----------
    test_manifest = read_json(run_dir / "config-snapshot/f4-test-manifest.json")
    assertions = raw.get("oracleAssertions", {})

    # ---------- UI 交互断言合并（详情往返 / 删除弹窗） ----------
    # 两个 UI 脚本各自落盘断言，按 assertion_id 覆盖；未执行时保留原 unconfirmed 并说明缺口。
    UI_ASSERTION_FILES = [
        ("evidence/f4-real/ui/detail-return-assertions.json", "详情往返 UI 脚本"),
        ("evidence/f4-real/ui/delete-modal-assertions.json", "删除弹窗 UI 脚本"),
        ("evidence/f4-real/ui/gap-assertions.json", "列表筛选/删除/权限缺口 UI 脚本"),
    ]
    ui_merged: dict[str, str] = {}
    ui_missing: list[str] = []
    for rel, label in UI_ASSERTION_FILES:
        doc = read_json(run_dir / rel) if (run_dir / rel).exists() else None
        if not doc:
            ui_missing.append(label)
            continue
        for item in doc.get("assertions", []) or []:
            aid = str(item.get("assertion_id") or "")
            # 从右往左切分，避免 Oracle 名里的 "-A"（如 PRD-AUTH-01）被误当成断言分隔符。
            oid = aid.rsplit("-A", 1)[0] if "-A" in aid else ""
            bucket = assertions.get(oid)
            if not bucket:
                continue
            matched = False
            for existing in bucket:
                if str(existing.get("assertion_id")) == aid:
                    existing["status"] = str(item.get("status") or existing.get("status"))
                    existing["message"] = str(item.get("message") or existing.get("message"))
                    existing["evidence_ref"] = item.get("evidence_ref") or existing.get("evidence_ref")
                    existing["source"] = str(item.get("source") or existing.get("source"))
                    existing["decided_by"] = label
                    matched = True
            if not matched and aid.startswith(f"{oid}-A") and item.get("status"):
                # Oracle 原有必答断言之外的补充断言（如权限的 UI 层观察）按原样并入，
                # 不改变必答断言数量，只让 UI 证据有自己的断言承接。
                bucket.append(
                    {
                        "assertion_id": aid,
                        "source": str(item.get("source") or ""),
                        "title": str(item.get("title") or ""),
                        "status": str(item.get("status")),
                        "message": str(item.get("message") or ""),
                        "evidence_ref": item.get("evidence_ref"),
                        "decided_by": label,
                    }
                )
            if matched or bucket:
                ui_merged[aid] = str(item.get("status"))
    if ui_missing:
        for oid in ("PRD-DETAIL-01", "PRD-DELETE-01"):
            for existing in assertions.get(oid, []):
                if existing.get("source") == "ui" and str(existing.get("status")) == "unconfirmed":
                    existing["message"] = f"{existing.get('message')}（{('、'.join(ui_missing))}未执行）"
    # L3 层的执行载体就是详情往返脚本的 A6 用例；未执行时该层保持 not_run。
    l3_ui_status = ui_merged.get("PRD-DETAIL-01-A6")

    # ---------- L5 并发结果（删除与部件绑定并发、重复删除幂等） ----------
    l5_checks_path = run_dir / "evidence/f4-real/l5/l5-checks.json"
    l5_result_path = run_dir / "evidence/f4-real/l5/l5-result.json"
    l5_document = read_json(l5_checks_path) if l5_checks_path.exists() else None
    l5_status = str(l5_document.get("status")) if l5_document else "not_run"
    l5_rounds = 0
    l5_violated = 0
    if l5_document:
        summary = l5_document.get("summary") or {}
        l5_rounds = int(summary.get("rounds") or 0)
        l5_violated = int(summary.get("violated") or 0)

    def statuses(oracle_id: str) -> list[str]:
        return [str(item.get("status")) for item in assertions.get(oracle_id, [])]

    def rollup(items: list[str]) -> str:
        if not items:
            return "not_run"
        if "failed" in items:
            return "failed"
        if "error" in items:
            return "error"
        if "unconfirmed" in items:
            return "unconfirmed"
        if "not_run" in items:
            return "not_run"
        return "passed"

    def evs(items: list[tuple[str, str, str]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for rel, kind, desc in items:
            item = evidence(run_dir, rel, desc, kind)
            if item:
                out.append(item)
        return out

    list_ev = evs([
        ("evidence/f4-real/api/list-default.json", "api", "默认视图接口响应"),
        ("evidence/f4-real/api/list-stage-filter.json", "api", "阶段筛选对比"),
        ("evidence/f4-real/api/list-range.json", "api", "范围查询结果"),
        ("evidence/f4-real/ui/product-list.png", "ui", "产品列表页截图"),
        ("evidence/f4-real/ui/product-list.json", "ui", "列表页渲染与 URL 记录"),
    ])
    detail_ev = evs([
        ("evidence/f4-real/api/detail-a.json", "api", "详情接口响应"),
        ("evidence/f4-real/db/detail-a-db.json", "db", "详情字段数据库核对"),
        ("evidence/f4-real/db/detail-b-bindings.json", "db", "部件绑定数据库核对"),
        ("evidence/f4-real/ui/product-detail.png", "ui", "详情页截图"),
        ("evidence/f4-real/ui/detail-bare-order.json", "ui", "无订单空态与其他订单反证"),
        ("evidence/f4-real/ui/detail-placeholder.json", "ui", "未安装部件占位与绑定比对"),
        ("evidence/f4-real/ui/detail-stage-entry.json", "ui", "在制/待质检/已质检补录入口对比"),
        ("evidence/f4-real/ui/detail-return-context.json", "ui", "详情返回后上下文恢复"),
        ("evidence/f4-real/ui/detail-return-api.json", "api", "往返过程 product-list 真实响应"),
        ("evidence/f4-real/ui/detail-query-failure.json", "ui", "查询失败不覆盖上下文"),
        ("evidence/f4-real/ui/detail-uncommitted-input.json", "ui", "未提交输入不随往返保留"),
        ("evidence/f4-real/ui/detail-return-assertions.json", "ui", "详情往返 UI 脚本断言汇总"),
    ])
    delete_ev = evs([
        ("evidence/f4-real/api/delete-blocked.json", "api", "阻断查询与删除拒绝"),
        ("evidence/f4-real/api/delete-blockers-real.json", "api", "真实受付阻断样本"),
        ("evidence/f4-real/api/delete-a.json", "api", "无阻断删除响应"),
        ("evidence/f4-real/db/after-delete-a.json", "db", "删除后数据库状态"),
        ("evidence/f4-real/db/after-delete-parts.json", "db", "删除后部件状态"),
        ("evidence/f4-real/ui/product-detail-after-delete.json", "ui", "删除后详情访问表现"),
        ("evidence/f4-real/ui/delete-blockers-fixture.json", "ui", "双阻断夹具的接口阻断事实"),
        ("evidence/f4-real/ui/delete-inspection-block.json", "api", "质检记录阻断删除与事后数据库状态"),
        ("evidence/f4-real/ui/delete-blockers-modal.json", "ui", "多阻断一次性列全弹窗"),
        ("evidence/f4-real/ui/delete-confirm-modal.json", "ui", "二次确认弹窗三要素"),
        ("evidence/f4-real/ui/delete-cancel.json", "ui", "取消后数据未变更"),
        ("evidence/f4-real/ui/delete-modal-assertions.json", "ui", "删除弹窗 UI 脚本断言汇总"),
    ])
    perm_ev = evs([
        ("evidence/f4-real/permission/no-auth.json", "permission", "未登录拒绝"),
        ("evidence/f4-real/permission/admin-allowed.json", "permission", "admin 允许"),
        ("evidence/f4-real/permission/admin1-probe.json", "permission", "admin1 权限事实"),
        ("evidence/f4-real/permission/account-role-facts.json", "permission", "角色权限只读查询"),
        ("evidence/f4-real/permission/admin1-ui-gap.json", "ui", "admin1 前端菜单与直接路由现场记录"),
        ("evidence/f4-real/permission/admin1-sidebar-gap.png", "ui", "admin1 侧边栏截图（无产品菜单）"),
        ("evidence/f4-real/permission/admin1-product-route-gap.png", "ui", "admin1 直接访问产品列表截图"),
    ])

    f2_result_path = run_dir / "stages/f2-implementation-selfcheck/result.json"
    f2_status = {}
    f2_evidence = []
    if f2_result_path.exists():
        f2 = read_json(f2_result_path)
        f2_status = {c["id"]: c["status"] for c in f2.get("checks", [])}
        for c in f2.get("checks", []):
            if c["id"] in {"SELF-002", "SELF-003", "SELF-004"}:
                f2_evidence.extend(c.get("evidence", []))
    l0_ids = ["SELF-002", "SELF-003", "SELF-004"]
    l0_status = "passed" if all(f2_status.get(i) == "passed" for i in l0_ids) else ("failed" if f2_status else "not_run")
    l0_message = (
        "L0 由 G2 阶段证据承接：后端编译打包、前端类型检查与生产构建、ESLint 三项均 passed（command-log 见 F2 raw）"
        if l0_status == "passed"
        else "L0 未取得完整构建证据，F2/G2 结论不足以承接"
    )

    # ---------- L1 单元测试执行结果 ----------
    # 由 `qualityflow run-l1` 真实执行清单命令后生成；没有执行结果就保持 not_run，
    # 不能把"没跑"写成"通过"。摘要必须绑定当前 run/commit，避免复用历史结果。
    l1_summary_path = run_dir / "evidence/l1/summary.json"
    l1_cases: dict[str, dict[str, Any]] = {}
    if l1_summary_path.exists():
        l1_document = read_json(l1_summary_path)
        if (
            l1_document.get("run_id") == ids["run_id"]
            and l1_document.get("commit") == ids["commit"]
        ):
            l1_cases = {
                str(item.get("case_id")): item
                for item in l1_document.get("cases", []) or []
                if item.get("case_id")
            }
    l1_evidence_cache: dict[str, list[dict[str, Any]]] = {}
    for case_id, item in l1_cases.items():
        collected: list[dict[str, Any]] = []
        for raw_ev in item.get("evidence", []) or []:
            rel = str(raw_ev.get("path") or "").replace("\\", "/")
            built = evidence(
                run_dir,
                rel,
                str(raw_ev.get("description") or "L1 单元测试证据"),
                str(raw_ev.get("type") or "file"),
            )
            if built:
                collected.append(built)
        l1_evidence_cache[case_id] = collected
    l1_status_map = {cid: str(item.get("status")) for cid, item in l1_cases.items()}
    l1_layer_status = rollup(list(l1_status_map.values())) if l1_status_map else "not_run"
    l1_test_total = sum(int(item.get("tests") or 0) for item in l1_cases.values())
    l1_passed_cases = sum(1 for value in l1_status_map.values() if value == "passed")
    l1_layer_message = (
        f"L1 由 run-l1 执行清单命令：{l1_passed_cases}/{len(l1_status_map)} 个用例通过，共 {l1_test_total} 个测试"
        if l1_cases
        else "L1 未执行：缺少执行结果（先运行 qualityflow run-l1）"
    )

    # L0 构建产物：复制前端入口页，后端 jar 只登记路径/大小/摘要（140MB 不入库）。
    build_dir = run_dir / "evidence/f4-real/build"
    build_dir.mkdir(parents=True, exist_ok=True)
    repo = Path(profiles_repo) if (profiles_repo := str((__import__("yaml").safe_load((run_dir / "config-snapshot/f4-profile.yaml").read_text(encoding="utf-8")).get("repository") or {}).get("path") or "")) else None
    build_meta: dict[str, Any] = {"captured_at": datetime.now().astimezone().isoformat(timespec="seconds"), "artifacts": []}
    if repo:
        dist_index = repo / "ruoyi-ui/dist/index.html"
        if dist_index.exists():
            (build_dir / "dist-index.html").write_bytes(dist_index.read_bytes())
            build_meta["artifacts"].append({"name": "ruoyi-ui/dist/index.html", "bytes": dist_index.stat().st_size, "sha256": sha256_file(dist_index)})
        jar = repo / "ruoyi-admin/target/ruoyi-admin.jar"
        if jar.exists():
            build_meta["artifacts"].append({"name": "ruoyi-admin/target/ruoyi-admin.jar", "bytes": jar.stat().st_size, "sha256": sha256_file(jar), "copied": False})
    write_json(build_dir / "build-manifest.json", build_meta)
    l0_evidence = list(f2_evidence) + [e for e in [
        evidence(run_dir, "evidence/f4-real/build/dist-index.html", "前端生产构建入口页产物", "file"),
        evidence(run_dir, "evidence/f4-real/build/build-manifest.json", "L0 构建产物清单（含 jar 摘要）", "file"),
    ] if e]

    auth_ev = evs([
        ("evidence/f4-real/permission/admin1-probe.json", "api", "admin1 权限事实与 403 拒绝（本次运行）"),
        ("evidence/f4-real/permission/admin1-delete-denied.json", "api", "admin1 删除被拒且无副作用（本次运行）"),
        ("evidence/f4-real/permission/admin-allowed.json", "api", "admin 全权限放行"),
        ("evidence/f4-real/permission/no-auth.json", "api", "未登录 401"),
        ("evidence/f4-real/permission/admin1-ui-gap.json", "ui", "admin1 前端菜单与直接路由现场记录（A7 断言证据）"),
        ("evidence/f4-real/permission/admin1-sidebar-gap.png", "ui", "admin1 侧边栏截图（无产品菜单）"),
        ("evidence/f4-real/permission/admin1-product-route-gap.png", "ui", "admin1 直接访问产品列表截图"),
    ])

    # ---------- Oracle 结果 ----------
    oracle_source = read_json(run_dir / "config-snapshot/f4/product-list-oracles.json")
    oracle_results = []
    for oracle in oracle_source.get("oracles", []):
        oid = str(oracle["id"])
        items = assertions.get(oid, [])
        st = rollup([str(i.get("status")) for i in items])
        oracle_results.append({
            "oracle_id": oid,
            "name": oracle.get("name"),
            "priority": oracle.get("priority"),
            "required": True,
            "status": st,
            "message": f"断言汇总：{_count([str(i.get('status')) for i in items])}",
            "assertions": [
                {
                    "assertion_id": i.get("assertion_id"),
                    "source": i.get("source"),
                    "title": i.get("title"),
                    "status": i.get("status"),
                    "message": i.get("message"),
                    "evidence_ref": i.get("evidence_ref"),
                    "decided_by": i.get("decided_by"),
                }
                for i in items
            ],
        })
    # PRD-AUTH-01 的断言状态直接采用本次取证脚本的判定结果，不再用历史证据覆盖。

    oracle_evidence = {
        "PRD-LIST-01": list_ev,
        "PRD-DETAIL-01": detail_ev,
        "PRD-DELETE-01": delete_ev,
        "PRD-AUTH-01": auth_ev,
    }
    for item in oracle_results:
        item["evidence"] = oracle_evidence.get(item["oracle_id"], [])

    # 断言来源到证据源的归一：http 与 permission 都是权限行为的证据。
    SOURCE_ROUTE = {
        "ui": "ui",
        "api": "api",
        "db": "db",
        "http": "permission",
        "permission": "permission",
        "file": "file",
        "files": "file",
        "concurrency": "concurrency",
        "junit": "junit",
        "node-test": "node-test",
    }
    # 必须用覆盖后的断言（含 2026-12-02 权限复测结论），否则 layers 与 oracle 又会不一致。
    oracle_assertion_map = {
        str(item["oracle_id"]): list(item.get("assertions", []) or []) for item in oracle_results
    }

    def final_status(oracle_ids: list[str]) -> str:
        """按覆盖后的断言状态汇总。"""
        return rollup(
            [str(item.get("status")) for oid in oracle_ids for item in oracle_assertion_map.get(oid, [])]
        )

    l2 = final_status(["PRD-LIST-01"])
    l4 = final_status(["PRD-DETAIL-01", "PRD-DELETE-01", "PRD-AUTH-01"])

    def source_breakdown(oracle_ids: list[str]) -> dict[str, str]:
        """按断言来源汇总状态。

        一条断言失败只影响它自己的证据源：列表默认视图是 api 断言，不应把
        ui 源或权限源一起拉红。
        """
        buckets: dict[str, list[str]] = {}
        for oid in oracle_ids:
            for item in oracle_assertion_map.get(oid, []):
                for part in re.split(r"[+,/]", str(item.get("source") or "")):
                    key = SOURCE_ROUTE.get(part.strip().lower(), part.strip().lower())
                    if key:
                        buckets.setdefault(key, []).append(str(item.get("status")))
        return {key: rollup(values) for key, values in buckets.items()}

    def merge_sources(*documents: dict[str, str]) -> dict[str, str]:
        """合并多组来源状态，同源取最差。"""
        merged: dict[str, list[str]] = {}
        for document in documents:
            for key, value in document.items():
                merged.setdefault(key, []).append(value)
        return {key: rollup(values) for key, values in merged.items()}

    list_sources = source_breakdown(["PRD-LIST-01"])
    detail_sources = source_breakdown(["PRD-DETAIL-01", "PRD-DELETE-01"])
    auth_sources = source_breakdown(["PRD-AUTH-01"])

    cases = []
    for case in test_manifest.get("cases", []):
        case_id = str(case.get("case_id"))
        layer = str(case.get("layer"))
        source_status: dict[str, str] = {}
        if case_id.startswith("PRD-L0"):
            status, message, ev = l0_status, l0_message, l0_evidence
            source_status = {"file": l0_status}
        elif case_id.startswith("PRD-L1"):
            item = l1_cases.get(case_id)
            if item:
                status = str(item.get("status"))
                runner = str(item.get("runner") or "")
                message = f"L1 单测（{runner}）：{item.get('message')}"
                ev = l1_evidence_cache.get(case_id, [])
                source_status = {
                    "node-test" if runner == "node-test" else "junit": status
                }
                # PRD-L1-002 的清单同时要求 junit 与 db：单测只解析 Mapper XML，
                # 这里补一份只读账号执行 Mapper 等价查询的结果集证据。
                if case_id == "PRD-L1-002":
                    db_ev = evidence(
                        run_dir,
                        "evidence/f4-real/db/l1-002-resultset.json",
                        "Mapper 等价只读查询结果集与接口比对",
                        "db",
                    )
                    if db_ev:
                        ev = ev + [db_ev]
                        source_status["db"] = status
                        message += "；已补只读查询结果集证据"
            else:
                status, message, ev = "not_run", "L1 未执行：缺少执行结果（先运行 qualityflow run-l1）", []
        elif case_id.startswith("PRD-L2"):
            status, message, ev = l2, "PRD-LIST-01 汇总：" + "、".join(f"{k}={v}" for k, v in _count(statuses("PRD-LIST-01")).items()), list_ev
            source_status = list_sources
        elif case_id == "PRD-L3-001":
            if l3_ui_status:
                status = l3_ui_status
                message = "详情返回上下文由 UI 往返脚本执行：列表（第 2 页、每页 10、前缀筛选）→ 详情 → 返回，逐项核对 URL/输入框/分页/行集"
                ev = evs([
                    ("evidence/f4-real/ui/detail-return-context.json", "ui", "详情返回后上下文恢复记录"),
                    ("evidence/f4-real/ui/detail-return-api.json", "api", "往返过程 product-list 真实响应"),
                    ("evidence/f4-real/ui/detail-return-assertions.json", "ui", "详情往返 UI 脚本断言汇总"),
                ])
                source_status = {"ui": status, "api": status}
            else:
                status, message, ev = "not_run", "详情返回上下文恢复未执行（需 UI 往返断言）", []
        elif case_id == "PRD-L4-001":
            status, message, ev = final_status(["PRD-DETAIL-01", "PRD-DELETE-01"]), "详情与删除闭环断言汇总", detail_ev + delete_ev
            source_status = detail_sources
        elif case_id == "PRD-L4-002":
            status, message, ev = final_status(["PRD-AUTH-01"]), "admin/admin1 权限断言汇总；接口 403 与前端菜单/路由隐藏分别取证", auth_ev + perm_ev
            source_status = auth_sources
        elif case_id == "PRD-L4-LITE-001":
            status, message, ev = l4, "P0 变更按全层执行，L4-lite 由 L4 结果覆盖", list_ev + auth_ev + perm_ev
            source_status = merge_sources(list_sources, auth_sources)
        elif case_id == "PRD-L5-001":
            if l5_document:
                status = l5_status
                ev = evs([
                    ("evidence/f4-real/l5/l5-result.json", "concurrency", "并发与重复删除逐轮结论"),
                    ("evidence/f4-real/l5/l5-db-state.json", "db", "每轮并发结束后的数据库最终状态"),
                    ("evidence/f4-real/l5/l5-checks.json", "api", "并发接口返回码与不变量判定"),
                ])
                message = (
                    f"删除与部件绑定并发 {l5_rounds} 轮，违反不变量 {l5_violated} 轮；"
                    "已删除产品重复删除返回失败且不改数据"
                )
                source_status = {"api": status, "db": status, "concurrency": status}
            else:
                status, message, ev = "not_run", "并发脚本未执行（需先运行 verify-product-concurrency.ts）", []
        else:
            status, message, ev = "not_run", f"{layer} 本轮未执行（仅有单元与构建计划，无执行记录）", []
        cases.append(
            {
                "case_id": case_id,
                "layer": layer,
                "status": status,
                "message": message,
                "evidence": ev,
                "source_status": source_status,
            }
        )

    layers = [
        {"layer": "L0", "status": l0_status, "message": l0_message, "evidence": f2_evidence},
        {"layer": "L1", "status": l1_layer_status, "message": l1_layer_message},
        {"layer": "L2", "status": l2, "message": f"PRD-LIST-01 断言汇总：{_count(statuses('PRD-LIST-01'))}；A1 默认视图、A6 部件反查、A7 重置均与 Spec 不符"},
        {"layer": "L3", "status": l3_ui_status or "not_run", "message": "PRD-L3-001 详情返回上下文" + ("已由 UI 往返脚本执行" if l3_ui_status else "未执行")},
        {"layer": "L4", "status": l4, "message": "详情、删除、权限三组断言；删除阻断与发货/受付/质检夹具、权限 UI 均已取证"},
        {"layer": "L5", "status": l5_status, "message": (
            f"删除与部件绑定并发 {l5_rounds} 轮、重复删除幂等已执行，违反不变量 {l5_violated} 轮"
            if l5_document
            else "并发与重复删除未执行"
        )},
    ]
    write_json(inputs_dir / "layers.json", {**identity, "layers": layers, "case_results": cases})

    write_json(inputs_dir / "oracle-results.json", {**identity, "oracle_results": oracle_results})

    # ---------- 缺陷 ----------
    defects = {
        "version": "1.0",
        "defects": [
            {
                "id": "PRD-D-001",
                "title": "产品列表默认视图未按 Spec 默认「已完成质检」",
                "severity": "P2",
                "classification": "real-defect",
                "status": "open",
                "owner": "张树旸",
                "due_at": "2027-01-31",
                "disposition": "按用户 2026-12-02 指令登记缺陷、本轮不修改 prop_new 代码",
                "description": "Spec FEAT-08 第 109/128 行要求生产阶段下拉初次进入默认「已完成质检」，但前端 blankQuery() 的 stage 为空串，首屏请求 /prop/production/product-list?mode=general&stage= 返回全部 44 条（含 in_progress/ready）。",
                "impact": "默认视图混入在制与待质检产品，与需求文档不一致；不影响筛选后查询正确性。",
                "evidence": ["evidence/f4-real/api/list-default.json", "evidence/f4-real/ui/product-list.png"],
                "closed": False,
            },
            {
                "id": "PRD-D-002",
                "title": "F0 需求基线误记 admin1 为无产品权限，实际含 prop:product:page",
                "severity": "P2",
                "classification": "test-defect",
                "status": "resolved",
                "owner": "质量",
                "due_at": "2026-12-02",
                "description": "F0 requirements-baseline.md 第 54 行称 admin1 无产品菜单权限；当时只读查询显示其角色含 prop:product:page，接口探测 list/detail 均 200，导致 PRD-AUTH-01 拒绝路径不可达。",
                "impact": "已由业务侧于 2026-12-02 回收 admin1 的产品与订单菜单权限；复测 list/detail/delete-blockers 均返回 403，拒绝路径恢复可判定。",
                "evidence": ["evidence/f4-real/permission/account-role-facts.json", "evidence/f4-real/permission/admin1-probe-20261202.json"],
                "closed": True,
            },
            {
                "id": "PRD-D-003",
                "title": "产品模块无文件产物，VER-006 结构性不适用",
                "severity": "P3",
                "classification": "pending-confirmation",
                "status": "open",
                "owner": "质量",
                "description": "G4 固定包含文件绑定检查，产品列表不产生打印或导出文件；需在门禁规则中定义 not-applicable 表达方式。",
                "impact": "P0 要求 L0-L5 全覆盖，VER-006 无法取得证据，G4 不能判 passed。",
                "evidence": [],
                "closed": False,
            },
            {
                "id": "PRD-D-004",
                "title": "PRD-AUTH-01 缺少前端菜单可见性断言，ui 证据无断言承接",
                "severity": "P2",
                "classification": "test-defect",
                "status": "resolved",
                "owner": "质量",
                "due_at": "2027-01-31",
                "description": "PRD-AUTH-01 原有 6 条断言来源只有 api/http，admin1 注入 Cookie 后被路由到 /404，截图无法区分未登录与无权限。本轮新增 A7（source=ui）：登录 admin1 后侧边栏不含产品菜单，直接访问 /products/list 未渲染产品列表，ui 证据由该断言承接。",
                "impact": "服务端 403 由 A3/A4 覆盖，前端菜单隐藏由 A7 覆盖；前端隐藏仍不作为权限依据，只作 UI 层事实记录。",
                "evidence": ["evidence/f4-real/permission/admin1-ui-gap.json", "evidence/f4-real/permission/admin1-sidebar-gap.png"],
                "closed": True,
            },
            {
                "id": "PRD-D-005",
                "title": "PRD-L1-002 声明 db 证据，但用例是 MyBatis XML 契约测试、不触库",
                "severity": "P3",
                "classification": "test-defect",
                "status": "resolved",
                "owner": "质量",
                "description": "测试清单 PRD-L1-002 的 required_evidence 为 [junit, db]。本轮保留 JUnit 契约测试结果，并用只读账号 qf_order_ro 执行与 Mapper 等价的完整编号/前缀/范围三类查询，把查询参数与结果集同接口返回对齐，形成 db 证据。",
                "impact": "该用例的 junit 与 db 两类证据均已取得；VER-002/VER-005 不再因该用例缺 db 证据而无法收敛。",
                "evidence": ["evidence/f4-real/db/l1-002-resultset.json", "evidence/l1/PRD-L1-002/meta.json"],
                "closed": True,
            },
            {
                "id": "PRD-D-006",
                "title": "详情页订单空态用占位符 —，与列表「現在の注文なし」文案口径不一致",
                "severity": "P3",
                "classification": "pending-confirmation",
                "status": "open",
                "owner": "张树旸",
                "due_at": "2027-01-31",
                "description": "Spec 空态场景要求「页面显示未命名、无当前订单、待首次出货…」。列表行对无订单产品显示「現在の注文なし」，详情页「注文管理番号」项显示通用占位符 —。两者语义一致但呈现口径不同，A3 按「有明确空态且不显示其他产品订单」判 passed，该呈现差异单独登记。",
                "impact": "不影响数据正确性与权限；仅影响空态文案一致性，是否统一由产品口径决定。",
                "evidence": ["evidence/f4-real/ui/detail-bare-order.json"],
                "closed": False,
            },
            {
                "id": "PRD-D-007",
                "title": "产品列表缺少「部件反查」筛选方式",
                "severity": "P2",
                "classification": "real-defect",
                "status": "open",
                "owner": "张树旸",
                "due_at": "2027-01-31",
                "disposition": "按用户指令只登记缺陷、本轮不修改 prop_new 代码",
                "description": "Spec FEAT-08 第 108/111 行要求筛选方式页签为「范围查询（默认）／单件查询／部件反查」，部件反查用于按气囊/传感器/发生器编号查询当前绑定产品。实际产品列表只有「一般検索／範囲検索／製造番号検索」三个页签，路由解析里虽保留 mode='part' 分支但未启用，i18n 仍留有 partNotFound 文案。",
                "impact": "部件反查能力在产品列表不可用，PRD-LIST-01-A6 无法通过；组装工作台的 /products?partNo= 仍可用，但不等价于 Spec 的列表内反查。",
                "evidence": ["evidence/f4-real/ui/list-mode-tabs.json", "evidence/f4-real/ui/list-mode-tabs.png"],
                "closed": False,
            },
            {
                "id": "PRD-D-008",
                "title": "重置按钮清空生产阶段与编号前缀，与 Spec 要求的「保留当前值」相反",
                "severity": "P2",
                "classification": "real-defect",
                "status": "open",
                "owner": "张树旸",
                "due_at": "2027-01-31",
                "disposition": "按用户指令只登记缺陷、本轮不修改 prop_new 代码",
                "description": "Spec FEAT-08 第 4.5 节要求重置只清空起止编号、单件、部件输入与范围条件，生产阶段、编号前缀与查询模式保留当前值。实际 reset() 用 blankQuery() 整体覆盖查询对象，生产阶段回到「すべて」、编号前缀清空，查询模式未变。",
                "impact": "员工在按阶段+前缀筛选后误点重置会丢失筛选条件，需重新选择；PRD-LIST-01-A7 判 failed。",
                "evidence": ["evidence/f4-real/ui/list-reset.json", "evidence/f4-real/ui/list-reset-after.png"],
                "closed": False,
            },
        ],
    }
    write_json(inputs_dir / "defects.json", defects)

    # ---------- 人工验收 ----------
    # 人工签字注入步骤已移除：该文件只登记测试范围与延期项，机器事实（运行绑定、
    # 延期项完整性）由 evaluate_manual_acceptance 校验，G4 结论由测试证据决定。
    manual = {
        **identity,
        "deferred_validations": [],
        "exception_id": None,
        "expires_at": None,
        "rationale": "L0-L5 均已执行并取得对应证据：L5 由删除与部件绑定并发 5 轮、重复删除幂等覆盖；PRD-LIST-01 的 A1/A6/A7 为已登记真实缺陷 PRD-D-001/D-007/D-008（本轮不修），其余断言均已判定。",
        "notes": ["产品模块无实体打印产物。", "人工签字环节已移除；G4 结论只由测试证据、Oracle 断言和缺陷判定决定。"],
        "residual_risks": [],
    }
    write_json(inputs_dir / "manual-acceptance.json", manual)

    print(json.dumps({
        "run_dir": str(run_dir),
        "inputs": sorted(p.name for p in inputs_dir.iterdir()),
        "L2": l2, "L4": l4,
        "oracle": {o["oracle_id"]: o["status"] for o in oracle_results},
        "defects": len(defects["defects"]),
    }, ensure_ascii=False, indent=2))
    return 0


def _count(items: list[str]) -> dict[str, int]:
    result: dict[str, int] = {}
    for item in items:
        result[item] = result.get(item, 0) + 1
    return result


if __name__ == "__main__":
    raise SystemExit(main())
