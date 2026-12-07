# -*- coding: utf-8 -*-
"""自动化链路（执行器 / 组装器 / 自动登记 / 编排器）测试。

覆盖重点不是"能跑"，而是失败关闭语义：
- manual 与未配置命令不得被代跑；
- 断言执行器缺少断言文件必须记 error 而不是 passed；
- compose 缺证据只能降级为 not_run；
- autogen 在 spec 缺失时必须判 failed；
- 编排器 dry-run 不产生副作用。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

QUALITYFLOW_ROOT = Path(__file__).resolve().parents[1]
if str(QUALITYFLOW_ROOT) not in sys.path:
    sys.path.insert(0, str(QUALITYFLOW_ROOT))

from adapters.autogen_stages import generate_f0  # noqa: E402
from adapters.f4_layered_verification.layer_runner import (  # noqa: E402
    _class_keys,
    _fresh_reports,
    _parse_junit_dir,
    _report_baseline,
    _surefire_dirs,
    _test_class_filter,
    normalize_layers,
    run_layers,
)
from adapters.f2_pr_selfcheck.git_adapter import _split_lines  # noqa: E402
from adapters.orchestrator import Orchestrator, build_parser  # noqa: E402
from tools.compose_f4_inputs import (  # noqa: E402
    _account_credentials,
    _readonly_db_config,
    _service_urls,
    compose,
    load_env_file,
)

CONFIG = QUALITYFLOW_ROOT / "config"


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _make_run(root: Path, *, module_id: str = "product-list", risk: str = "P0") -> Path:
    """构造一个最小可用的 run 目录，配置从真实 config 复制。"""
    run_dir = root / "run"
    snapshot = run_dir / "config-snapshot"
    (snapshot / "gates").mkdir(parents=True, exist_ok=True)
    (snapshot / "f4").mkdir(parents=True, exist_ok=True)
    shutil.copy2(CONFIG / "pipeline.yaml", snapshot / "pipeline.yaml")
    for gate in (CONFIG / "gates").glob("*.yaml"):
        shutil.copy2(gate, snapshot / "gates" / gate.name)
    shutil.copy2(CONFIG / "modules" / f"{module_id}.yaml", snapshot / "module.yaml")
    shutil.copy2(CONFIG / "profiles" / f"{module_id}-f4.yaml", snapshot / "f4-profile.yaml")
    shutil.copy2(CONFIG / "profiles" / f"{module_id}-stage3.yaml", snapshot / "stage3-profile.yaml")
    shutil.copy2(CONFIG / "profiles" / f"{module_id}-stage4.yaml", snapshot / "stage4-profile.yaml")
    shutil.copy2(CONFIG / "f4" / f"{module_id}-test-manifest.json", snapshot / "f4-test-manifest.json")
    shutil.copy2(CONFIG / "oracles" / f"{module_id}-oracles.json", snapshot / "f4" / f"{module_id}-oracles.json")
    _write_json(
        run_dir / "run-manifest.json",
        {
            "schema_version": "1.0",
            "run_id": "RUN-AUTO-001",
            "change_id": "AUTO-001",
            "module": module_id,
            "risk_level": risk,
            "commit": "0123456789abcdef0123456789abcdef01234567",
            "base_commit": "0123456789abcdef0123456789abcdef0123456",
            "working_tree": {"status": "dirty", "diff_hash": None},
            "environment": {"name": "test", "fingerprint": "qf-test-001"},
            "owners": {"author": "作者", "reviewer": "评审人", "approver": "审批人"},
            "stages": [],
        },
    )
    return run_dir


class EnvironmentInputTest(unittest.TestCase):
    """环境文件必须能复用现有只读库命名，不能被硬编码端口误导。"""

    def test_env_file_merges_without_overriding_process_values(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / ".env"
            path.write_text("DB_PORT=13306\nQF_ORDER_DB_READONLY_USER=qf_ro\nexport QF_ORDER_DB_READONLY_NAME='prop_dev'\n", encoding="utf-8")
            env = load_env_file(path, base={"DB_PORT": "3306"})
            self.assertEqual(env["DB_PORT"], "3306")
            self.assertEqual(env["QF_ORDER_DB_READONLY_USER"], "qf_ro")
            self.assertEqual(env["QF_ORDER_DB_READONLY_NAME"], "prop_dev")

    def test_readonly_db_accepts_order_readonly_alias_and_real_port(self) -> None:
        config = _readonly_db_config(
            {
                "QF_ORDER_DB_READONLY_HOST": "127.0.0.1",
                "QF_ORDER_DB_READONLY_PORT": "13306",
                "QF_ORDER_DB_READONLY_USER": "qf_ro",
                "QF_ORDER_DB_READONLY_PASSWORD": "secret",
                "QF_ORDER_DB_READONLY_NAME": "prop_dev",
            }
        )
        self.assertEqual(config["port"], "13306")
        self.assertEqual(config["user"], "qf_ro")
        self.assertEqual(config["database"], "prop_dev")

    def test_service_urls_can_be_derived_from_app_base_and_api_prefix(self) -> None:
        urls = _service_urls(
            {
                "APP_BASE_URL": "http://localhost:8090/",
                "APP_API_PREFIX": "/dev-api",
            }
        )
        self.assertEqual(urls["backend"], "http://localhost:8090/dev-api")
        self.assertEqual(urls["frontend"], "http://localhost:8090")

    def test_explicit_service_urls_override_app_base(self) -> None:
        urls = _service_urls(
            {
                "APP_BASE_URL": "http://localhost:8090",
                "APP_API_PREFIX": "/dev-api",
                "QF_BACKEND_URL": "http://127.0.0.1:9000/api",
                "QF_FRONTEND_URL": "http://127.0.0.1:9001",
            }
        )
        self.assertEqual(urls["backend"], "http://127.0.0.1:9000/api")
        self.assertEqual(urls["frontend"], "http://127.0.0.1:9001")

    def test_account_role_env_can_reuse_existing_admin_login(self) -> None:
        username, password, ref = _account_credentials(
            "return-admin",
            {
                "role_env": {
                    "return-admin": {
                        "username": ["QF_USER_RETURN_ADMIN", "APP_LOGIN_USER"],
                        "password": ["QF_PASSWORD_RETURN_ADMIN", "APP_LOGIN_PASSWORD"],
                    }
                }
            },
            {"APP_LOGIN_USER": "admin", "APP_LOGIN_PASSWORD": "secret"},
        )
        self.assertEqual(username, "admin")
        self.assertEqual(password, "secret")
        self.assertIn("APP_LOGIN_PASSWORD", ref)


class LayerRunnerTest(unittest.TestCase):
    """分层执行器的选择与失败关闭。"""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.run_dir = _make_run(self.root)
        self.snapshot_manifest = self.run_dir / "config-snapshot" / "f4-test-manifest.json"

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_normalize_layers(self) -> None:
        self.assertEqual(normalize_layers("L2"), ["L2"])
        self.assertEqual(normalize_layers("l1,l4-LITE"), ["L1", "L4-lite"])
        self.assertEqual(normalize_layers("all"), ["L0", "L0-lite", "L1", "L2", "L3", "L4", "L4-lite", "L5"])
        self.assertEqual(normalize_layers(None), ["L1"])
        with self.assertRaises(ValueError):
            normalize_layers("L9")

    def test_manual_and_missing_command_are_not_run(self) -> None:
        manifest = {
            "cases": [
                {"case_id": "T-MANUAL-001", "layer": "L3", "runner": "manual", "command": ["echo", "should-not-run"]},
                {"case_id": "T-NOCMD-001", "layer": "L3", "runner": "tsx-runtime", "command": []},
            ]
        }
        _write_json(self.run_dir / "cases.json", manifest)
        args = argparse.Namespace(run_dir=str(self.run_dir), layer="L3", case="", test_manifest=str(self.run_dir / "cases.json"), timeout=30)
        code = run_layers(args)
        self.assertEqual(code, 0)
        summary = json.loads((self.run_dir / "evidence" / "f4" / "summary.json").read_text(encoding="utf-8"))
        statuses = {item["case_id"]: item["status"] for item in summary["cases"]}
        self.assertEqual(statuses["T-MANUAL-001"], "not_run")
        self.assertEqual(statuses["T-NOCMD-001"], "not_run")
        # 未执行不得留下命令日志，证明没有代跑。
        self.assertFalse((self.run_dir / "evidence" / "f4" / "T-MANUAL-001" / "command.log").exists())

    def test_assertion_runner_without_assertions_is_error(self) -> None:
        script = self.root / "noop.py"
        script.write_text("print('done')\n", encoding="utf-8")
        manifest = {
            "cases": [
                {
                    "case_id": "T-TSX-001",
                    "layer": "L2",
                    "runner": "tsx-runtime",
                    "command": [sys.executable, str(script)],
                    "cwd": str(self.root),
                }
            ]
        }
        _write_json(self.run_dir / "cases.json", manifest)
        args = argparse.Namespace(run_dir=str(self.run_dir), layer="L2", case="", test_manifest=str(self.run_dir / "cases.json"), timeout=60)
        code = run_layers(args)
        self.assertEqual(code, 1)
        meta = json.loads(
            (self.run_dir / "evidence" / "f4" / "T-TSX-001" / "meta.json").read_text(encoding="utf-8")
        )
        self.assertEqual(meta["status"], "error")
        self.assertIn("assertions.json", meta["message"])

    def test_assertion_runner_reads_assertions(self) -> None:
        script = self.root / "write_assertions.py"
        script.write_text(
            "import json, os, pathlib\n"
            "d = pathlib.Path(os.environ['QF_EVIDENCE_DIR'])\n"
            "d.mkdir(parents=True, exist_ok=True)\n"
            "(d / 'assertions.json').write_text(json.dumps("
            "{'assertions': [{'assertion_id': 'PRD-AUTH-01-A7', 'source': 'permission', 'status': 'passed'}]}),"
            " encoding='utf-8')\n",
            encoding="utf-8",
        )
        manifest = {
            "cases": [
                {
                    "case_id": "T-TSX-002",
                    "layer": "L4",
                    "runner": "tsx-runtime",
                    "command": [sys.executable, str(script)],
                    "cwd": str(self.root),
                }
            ]
        }
        _write_json(self.run_dir / "cases.json", manifest)
        args = argparse.Namespace(run_dir=str(self.run_dir), layer="L4", case="", test_manifest=str(self.run_dir / "cases.json"), timeout=60)
        code = run_layers(args)
        self.assertEqual(code, 0)
        meta = json.loads(
            (self.run_dir / "evidence" / "f4" / "T-TSX-002" / "meta.json").read_text(encoding="utf-8")
        )
        self.assertEqual(meta["status"], "passed")
        self.assertIn("1 条断言全部通过", meta["message"])

    def test_junit_failure_detail_is_preserved(self) -> None:
        report = self.root / "TEST-com.x.TemplateTest.xml"
        report.write_text(
            "<testsuite tests='1' failures='0' errors='1'>"
            "<testcase name='templateHash' classname='com.x.TemplateTest'>"
            "<error message='template mismatch'>template resource hash mismatch</error>"
            "</testcase></testsuite>",
            encoding="utf-8",
        )
        parsed = _parse_junit_dir([report])
        self.assertEqual(parsed["counts"]["error"], 1)
        self.assertIn("templateHash", parsed["messages"][0])
        self.assertIn("template resource hash mismatch", parsed["messages"][0])

    def test_assertion_runner_nonzero_exit_cannot_pass(self) -> None:
        """进程退出非 0 时，即使脚本写了全绿断言，也必须按执行协议错误关闭。"""
        script = self.root / "exit_nonzero.py"
        script.write_text(
            "import json, os, pathlib, sys\n"
            "d = pathlib.Path(os.environ['QF_EVIDENCE_DIR'])\n"
            "d.mkdir(parents=True, exist_ok=True)\n"
            "(d / 'assertions.json').write_text(json.dumps("
            "{'assertions': [{'assertion_id': 'PRD-AUTH-01-A7', 'source': 'permission', 'status': 'passed'}]}),"
            " encoding='utf-8')\n"
            "sys.exit(7)\n",
            encoding="utf-8",
        )
        manifest = {
            "cases": [
                {
                    "case_id": "T-TSX-EXIT-7",
                    "layer": "L4",
                    "runner": "tsx-runtime",
                    "command": [sys.executable, str(script)],
                    "cwd": str(self.root),
                }
            ]
        }
        _write_json(self.run_dir / "cases.json", manifest)
        args = argparse.Namespace(
            run_dir=str(self.run_dir), layer="L4", case="", test_manifest=str(self.run_dir / "cases.json"), timeout=60
        )
        code = run_layers(args)
        self.assertEqual(code, 1)
        meta = json.loads(
            (self.run_dir / "evidence" / "f4" / "T-TSX-EXIT-7" / "meta.json").read_text(encoding="utf-8")
        )
        self.assertEqual(meta["status"], "error")
        self.assertEqual(meta["exit_code"], 7)
        self.assertIn("退出协议不一致", meta["message"])

    def test_stale_assertions_are_not_reused(self) -> None:
        """上一轮遗留的 assertions.json 不得让本轮"没产出断言"变成通过。"""
        stale_dir = self.run_dir / "evidence" / "f4" / "T-TSX-003"
        _write_json(
            stale_dir / "assertions.json",
            {"assertions": [{"assertion_id": "OLD-A1", "source": "ui", "status": "passed"}]},
        )
        script = self.root / "noop2.py"
        script.write_text("print('done')\n", encoding="utf-8")
        manifest = {
            "cases": [
                {
                    "case_id": "T-TSX-003",
                    "layer": "L4",
                    "runner": "tsx-runtime",
                    "command": [sys.executable, str(script)],
                    "cwd": str(self.root),
                }
            ]
        }
        _write_json(self.run_dir / "cases.json", manifest)
        args = argparse.Namespace(
            run_dir=str(self.run_dir), layer="L4", case="", test_manifest=str(self.run_dir / "cases.json"), timeout=60
        )
        code = run_layers(args)
        self.assertEqual(code, 1)
        meta = json.loads(
            (self.run_dir / "evidence" / "f4" / "T-TSX-003" / "meta.json").read_text(encoding="utf-8")
        )
        self.assertEqual(meta["status"], "error")
        self.assertFalse((stale_dir / "assertions.json").exists())

    def test_surefire_dirs_are_deduplicated(self) -> None:
        """显式目录会被通配符重复命中，去重后只应出现一次。"""
        reports = self.root / "ruoyi-prop" / "target" / "surefire-reports"
        reports.mkdir(parents=True)
        found = _surefire_dirs(self.root)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0], reports.resolve())

    def test_only_fresh_reports_are_collected(self) -> None:
        """执行前就存在且未被改写的报表必须排除，被重写的才计入。"""
        reports = self.root / "target" / "surefire-reports"
        reports.mkdir(parents=True)
        stale = reports / "TEST-com.x.OldTest.xml"
        stale.write_text("<testsuite tests='1'/>", encoding="utf-8")
        baseline = _report_baseline([reports], "TEST-*.xml")
        fresh_file = reports / "TEST-com.x.NewTest.xml"
        fresh_file.write_text("<testsuite tests='2'/>", encoding="utf-8")
        collected = _fresh_reports([reports], "TEST-*.xml", baseline)
        self.assertEqual([item.name for item in collected], ["TEST-com.x.NewTest.xml"])
        # 旧报表被本次重写（大小变化）时也应计入。
        stale.write_text("<testsuite tests='9'/>", encoding="utf-8")
        collected = _fresh_reports([reports], "TEST-*.xml", baseline)
        self.assertIn("TEST-com.x.OldTest.xml", [item.name for item in collected])

    def test_test_class_filter_matches_inner_classes(self) -> None:
        command = ["mvn", "-pl", "ruoyi-prop", "-Dtest=FooTest,BarTest#case1", "test"]
        self.assertEqual(_test_class_filter(command), {"FooTest", "BarTest"})
        self.assertIn("FooTest", _class_keys("TEST-com.x.FooTest$Inner"))
        self.assertEqual(_class_keys("TEST-com.x.FooTest"), {"FooTest"})


class GitPathTest(unittest.TestCase):
    def test_octal_escaped_path_is_decoded(self) -> None:
        """git 默认把非 ASCII 路径写成八进制转义，必须还原后才能和白名单匹配。"""
        lines = _split_lines('"docs/spec/\\346\\250\\241\\346\\235\\277/README.md"\nruoyi-ui/src/api/return.js\n')
        self.assertEqual(lines, ["docs/spec/模板/README.md", "ruoyi-ui/src/api/return.js"])


class ComposeTest(unittest.TestCase):
    """通用组装器只搬运真实证据。"""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.run_dir = _make_run(self.root)
        self.env = {
            "QF_BACKEND_URL": "http://127.0.0.1:1/dev-api",
            "QF_FRONTEND_URL": "http://127.0.0.1:1",
            "QF_RO_DB_HOST": "127.0.0.1",
            "QF_RO_DB_PORT": "1",
            "QF_RO_DB_USER": "qf_readonly",
            "QF_RO_DB_NAME": "test",
            "QF_USER_PRODUCT_ADMIN": "",
            "QF_PASSWORD_PRODUCT_ADMIN": "",
        }

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_missing_evidence_degrades_to_not_run(self) -> None:
        summary = compose(self.run_dir, module_id="product-list", env=self.env)
        inputs = self.run_dir / "stages" / "f4-layered-verification" / "inputs"
        layers = json.loads((inputs / "layers.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["executed_cases"], 0)
        self.assertTrue(layers["current_evidence"])
        self.assertEqual(layers["run_id"], "RUN-AUTO-001")
        self.assertEqual(layers["commit"], "0123456789abcdef0123456789abcdef01234567")
        for case in layers["case_results"]:
            self.assertEqual(case["status"], "not_run")

        oracles = json.loads((inputs / "oracle-results.json").read_text(encoding="utf-8"))
        # 未执行时所有必需断言都必须是 unconfirmed，不得凭空 passed。
        for oracle in oracles["oracle_results"]:
            for assertion in oracle["assertions"]:
                self.assertNotEqual(assertion["status"], "passed")

        environment = json.loads((inputs / "environment-snapshot.json").read_text(encoding="utf-8"))
        self.assertFalse(environment["production"])
        self.assertTrue(environment["current"])
        self.assertEqual(environment["database"]["read_only"], False)

    def test_executed_case_carries_evidence_and_source_status(self) -> None:
        evidence_dir = self.run_dir / "evidence" / "f4" / "PRD-L4-002"
        evidence_dir.mkdir(parents=True, exist_ok=True)
        artifact = evidence_dir / "probe.json"
        _write_json(artifact, {"ok": True})
        _write_json(
            evidence_dir / "meta.json",
            {
                "case_id": "PRD-L4-002",
                "layer": "L4",
                "status": "passed",
                "message": "2 条断言全部通过",
                "evidence": [{"type": "file", "path": "evidence/f4/PRD-L4-002/probe.json", "description": "探测结果"}],
                "assertions": [
                    {
                        "assertion_id": "PRD-AUTH-01-A7",
                        "source": "permission",
                        "status": "passed",
                        "evidence_ref": "evidence/f4/PRD-L4-002/probe.json",
                    }
                ],
            },
        )
        compose(self.run_dir, module_id="product-list", env=self.env)
        layers = json.loads(
            (self.run_dir / "stages" / "f4-layered-verification" / "inputs" / "layers.json").read_text(encoding="utf-8")
        )
        target = next(item for item in layers["case_results"] if item["case_id"] == "PRD-L4-002")
        self.assertEqual(target["status"], "passed")
        self.assertIn("permission", target.get("source_status", {}))
        self.assertTrue(any(item.get("sha256") for item in target["evidence"]))

    def test_l0_inherits_upstream_f2_conclusion(self) -> None:
        """L0 是承接层：必须采信 F2 结论，并把证据归一为 file 类型。"""
        stage = self.run_dir / "stages" / "f2-implementation-selfcheck"
        raw = stage / "raw" / "attempt-1"
        raw.mkdir(parents=True, exist_ok=True)
        log = raw / "backend-build.log"
        log.write_text("BUILD SUCCESS", encoding="utf-8")
        _write_json(
            stage / "result.json",
            {
                "outcome": "block",
                "checks": [
                    {
                        "id": "SELF-002",
                        "status": "passed",
                        "message": "后端编译和打包通过",
                        "evidence": [
                            {
                                "type": "command-log",
                                "path": "stages/f2-implementation-selfcheck/raw/attempt-1/backend-build.log",
                            }
                        ],
                    },
                    {
                        "id": "SELF-003",
                        "status": "failed",
                        "message": "前端生产构建失败：dist 被沙箱拦截",
                        "evidence": [],
                    },
                ],
            },
        )
        compose(self.run_dir, module_id="product-list", env=self.env)
        layers = json.loads(
            (self.run_dir / "stages" / "f4-layered-verification" / "inputs" / "layers.json").read_text(encoding="utf-8")
        )
        target = next(item for item in layers["case_results"] if item["case_id"] == "PRD-L0-001")
        self.assertEqual(target["status"], "failed")
        self.assertIn("承接 F2 自审", target["message"])
        self.assertIn("前端类型检查与生产构建失败", target["message"])
        self.assertIn("dist 被沙箱拦截", target["message"])
        # 承接的日志必须按 file 登记，否则 manifest 的 required_evidence=[file] 永远对不上。
        self.assertTrue(target["evidence"])
        self.assertTrue(all(item["type"] == "file" for item in target["evidence"]))

    def test_oracle_missing_assertion_cites_related_case(self) -> None:
        """断言缺失时必须写明关联用例及其状态，不能只写“未确认”。"""
        compose(self.run_dir, module_id="product-list", env=self.env)
        oracles = json.loads(
            (self.run_dir / "stages" / "f4-layered-verification" / "inputs" / "oracle-results.json").read_text(
                encoding="utf-8"
            )
        )
        messages = [
            assertion["message"]
            for oracle in oracles["oracle_results"]
            for assertion in oracle["assertions"]
        ]
        self.assertTrue(messages)
        self.assertTrue(any("关联用例" in item for item in messages))
        self.assertTrue(any("未执行" in item for item in messages))


class AutogenTest(unittest.TestCase):
    """F0 自动登记必须如实反映配置缺口。"""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.run_dir = _make_run(self.root)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_missing_spec_blocks_req001(self) -> None:
        module_path = self.run_dir / "config-snapshot" / "module.yaml"
        text = module_path.read_text(encoding="utf-8")
        text = text.replace("spec.md", "spec-does-not-exist.md")
        module_path.write_text(text, encoding="utf-8")
        result = generate_f0(self.run_dir)
        statuses = {item["id"]: item["status"] for item in result["checks"]}
        self.assertEqual(statuses["REQ-001"], "failed")
        self.assertEqual(result["outcome"], "block")
        self.assertEqual(result["decision"]["decided_by"], "auto-policy")

    def test_generated_result_passes_structural_expectations(self) -> None:
        result = generate_f0(self.run_dir)
        self.assertEqual(result["outcome"], "pass")
        self.assertEqual(result["summary"]["total"], len(result["checks"]))
        for check in result["checks"]:
            if check["status"] == "passed":
                self.assertTrue(check["evidence"], f"{check['id']} 缺少证据")
                for item in check["evidence"]:
                    path = self.run_dir / item["path"]
                    self.assertTrue(path.is_file(), f"证据文件不存在：{item['path']}")
                    self.assertTrue(item["sha256"])


class OrchestratorTest(unittest.TestCase):
    """编排器的计划与断点行为。"""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        (self.repo / "marker.txt").write_text("x", encoding="utf-8")

    def tearDown(self) -> None:
        self._temp.cleanup()

    def _args(self, **overrides: object) -> argparse.Namespace:
        args = build_parser().parse_args(
            [
                "--change-id",
                "AUTO-002",
                "--module",
                "product-list",
                "--risk-level",
                "P0",
                "--repo-root",
                str(self.repo),
                "--runs-root",
                str(self.root / "runs"),
            ]
        )
        for key, value in overrides.items():
            setattr(args, key, value)
        return args

    def test_dry_run_executes_nothing(self) -> None:
        args = self._args(dry_run=True)
        orchestrator = Orchestrator(args)
        code = orchestrator.run()
        self.assertEqual(code, 0)
        self.assertFalse((self.root / "runs").exists())
        self.assertEqual(orchestrator.steps, [])

    def test_preflight_blocks_without_git_repo(self) -> None:
        args = self._args()
        orchestrator = Orchestrator(args)
        orchestrator.step_preflight()
        self.assertTrue(orchestrator.fatal)
        self.assertEqual(orchestrator.exit_code(), 2)
        self.assertIn("提交", orchestrator.steps[-1]["message"])

    def test_resume_skips_earlier_steps(self) -> None:
        args = self._args(resume_from="F4-judge")
        orchestrator = Orchestrator(args)
        self.assertTrue(orchestrator._done("F3"))
        self.assertFalse(orchestrator._done("F4-judge"))
        self.assertFalse(orchestrator._done("validate-run"))


if __name__ == "__main__":
    unittest.main()
