# -*- coding: utf-8 -*-
"""阶段3适配器夹具测试。

这些测试只验证质量工具自身的行为，不执行订单产品单元测试。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

QUALITYFLOW_ROOT = Path(__file__).resolve().parents[1]
if str(QUALITYFLOW_ROOT) not in sys.path:
    sys.path.insert(0, str(QUALITYFLOW_ROOT))

from adapters.f2_pr_selfcheck.architecture_adapter import run_architecture_check
from adapters.f2_pr_selfcheck.common import CommandResult, command_env, write_json
from adapters.f2_pr_selfcheck.coderabbit_adapter import run_coderabbit_cli
from adapters.f2_pr_selfcheck.external_review_adapter import import_external_review
from adapters.f2_pr_selfcheck.pr_metadata_adapter import load_pr_metadata
from adapters.f2_pr_selfcheck.git_adapter import capture_repository
from adapters.f2_pr_selfcheck.lint_adapter import evaluate_lint, parse_lint_issues
from adapters.f2_pr_selfcheck.scope_adapter import check_scope
from adapters.f2_pr_selfcheck.result_writer import make_check, write_stage3_result
from adapters.f2_pr_selfcheck.secret_adapter import scan_secrets
from adapters.f2_pr_selfcheck.self_review_adapter import validate_self_review
from adapters.f2_pr_selfcheck.semgrep_adapter import normalize_semgrep, run_semgrep


class Stage3AdapterTest(unittest.TestCase):
    """覆盖阶段3外部工具适配器的最小契约。"""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.repo = self.root / "repo"
        self.run_dir = self.root / "run"
        self.raw_dir = self.run_dir / "stages" / "f2-implementation-pr-selfcheck" / "raw" / "attempt-001"
        self.stage_dir = self.run_dir / "stages" / "f2-implementation-pr-selfcheck"
        self.repo.mkdir(parents=True)
        self.raw_dir.mkdir(parents=True)
        self.stage_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def _command_result(self, *, exit_code: int, stdout: str = "", stderr: str = "", error: str = "") -> CommandResult:
        """构造可复用的命令结果。"""
        return CommandResult(
            check_id="SELF-TEST",
            command=["test-tool"],
            cwd=str(self.repo),
            started_at="2026-11-24T10:00:00+08:00",
            finished_at="2026-11-24T10:00:01+08:00",
            duration_sec=1.0,
            exit_code=exit_code,
            timed_out=False,
            stdout=stdout,
            stderr=stderr,
            error=error,
            log_path=None,
        )

    def test_pr_metadata_file_is_loaded(self) -> None:
        """PR元数据文件应被读取并补齐提交信息。"""
        pr_file = self.root / "pr.json"
        write_json(pr_file, {"title": "FEAT-10 订单修复", "body": "需求追溯", "number": 12})
        payload, reason = load_pr_metadata(pr_file=pr_file, pr_url=None, base_sha="base", head_sha="head")
        self.assertEqual("", reason)
        self.assertIsNotNone(payload)
        self.assertEqual("FEAT-10 订单修复", payload["title"])
        self.assertEqual("base", payload["base_sha"])
        self.assertEqual("head", payload["head_sha"])

    def test_external_review_not_run_without_input(self) -> None:
        """未提供评审文件和CLI时，外部评审必须标记为not_run。"""
        result = import_external_review(
            pr_metadata=None,
            review_file=None,
            provider=None,
            config={
                "providers": ["coderabbit", "cnb-codebuddy"],
                "default_provider": "coderabbit",
                "accepted_dispositions": ["pending", "resolved", "false-positive"],
                "closed_dispositions": ["resolved", "false-positive"],
                "cli": {"enabled": False},
            },
            repo_root=self.repo,
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
            env={},
        )
        self.assertEqual("not_run", result["status"])
        self.assertEqual(0, result["payload"]["summary"]["total"])

    def test_coderabbit_review_passed_after_disposition(self) -> None:
        """已处置的CodeRabbit评论应判定为passed。"""
        review_file = self.root / "coderabbit.json"
        write_json(
            review_file,
            {
                "provider": "coderabbit",
                "toolVersion": "1.2.3",
                "comments": [
                    {
                        "id": "CR-1",
                        "severity": "high",
                        "path": "ruoyi-prop/src/main/java/com/ruoyi/prop/order/OrderService.java",
                        "line": 42,
                        "message": "分页参数存在越界风险",
                        "disposition": "resolved",
                    }
                ],
            },
        )
        result = import_external_review(
            pr_metadata={"title": "FEAT-10 订单修复", "body": "修复分页", "base_sha": "base", "head_sha": "head"},
            review_file=review_file,
            provider="coderabbit",
            config={
                "providers": ["coderabbit", "cnb-codebuddy"],
                "accepted_dispositions": ["pending", "resolved", "false-positive"],
                "closed_dispositions": ["resolved", "false-positive"],
                "cli": {"enabled": False},
            },
            repo_root=self.repo,
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
            env={},
        )
        self.assertEqual("passed", result["status"])
        self.assertEqual(0, result["payload"]["summary"]["pending"])
        self.assertEqual("coderabbit", result["findings"][0]["provider"])
        self.assertEqual("1.2.3", result["findings"][0]["tool_version"])

    def test_cnb_codebuddy_pending_is_unconfirmed(self) -> None:
        """未处置的CNB CodeBuddy评论必须保持未确认。"""
        review_file = self.root / "codebuddy.json"
        write_json(
            review_file,
            [
                {
                    "id": "CB-2",
                    "provider": "cnb-codebuddy",
                    "severity": "high",
                    "message": "权限检查缺失",
                    "disposition": "pending",
                }
            ],
        )
        result = import_external_review(
            pr_metadata={"title": "FEAT-10 订单修复", "body": "权限修复"},
            review_file=review_file,
            provider="cnb-codebuddy",
            config={
                "providers": ["coderabbit", "cnb-codebuddy"],
                "accepted_dispositions": ["pending", "resolved"],
                "closed_dispositions": ["resolved"],
                "cli": {"enabled": False},
            },
            repo_root=self.repo,
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
            env={},
        )
        self.assertEqual("unconfirmed", result["status"])
        self.assertEqual(1, result["payload"]["summary"]["highPending"])
        self.assertEqual("cnb-codebuddy", result["findings"][0]["source"])

    def test_semgrep_execution_error_is_not_passed(self) -> None:
        """Semgrep返回扫描错误时即使没有结果也不能判为通过。"""
        completed = self._command_result(
            exit_code=1,
            stdout=json.dumps({"results": [], "errors": [{"message": "规则加载失败"}]}),
        )
        with mock.patch("adapters.f2_pr_selfcheck.semgrep_adapter.find_executable", return_value="semgrep"), mock.patch(
            "adapters.f2_pr_selfcheck.semgrep_adapter.run_command", return_value=completed
        ):
            result = run_semgrep(
                profile={
                    "semgrep": {
                        "configs": ["p/java"],
                        "targets": ["."],
                        "scan_mode": "configured-targets",
                        "blocking_severities": ["ERROR"],
                    }
                },
                repo_root=self.repo,
                raw_dir=self.raw_dir,
                run_dir=self.run_dir,
                changed_files=["OrderService.java"],
                env={},
            )
        self.assertEqual("error", result["status"])
        self.assertIn("执行失败", result["message"])

    def test_semgrep_version_mismatch_is_error(self) -> None:
        """Semgrep实际版本与配置不一致时不得通过。"""
        payload = {"version": "1.186.0", "results": [], "errors": []}
        completed = self._command_result(exit_code=0, stdout=json.dumps(payload))
        with mock.patch("adapters.f2_pr_selfcheck.semgrep_adapter.find_executable", return_value="semgrep"), mock.patch(
            "adapters.f2_pr_selfcheck.semgrep_adapter.run_command", return_value=completed
        ):
            result = run_semgrep(
                profile={
                    "semgrep": {
                        "configs": ["p/java"],
                        "targets": ["."],
                        "scan_mode": "configured-targets",
                        "blocking_severities": ["ERROR"],
                        "expected_version": "1.187.0",
                    }
                },
                repo_root=self.repo,
                raw_dir=self.raw_dir,
                run_dir=self.run_dir,
                changed_files=["OrderService.java"],
                env={},
            )
        self.assertEqual("error", result["status"])
        self.assertIn("版本不匹配", result["message"])

    def test_command_env_removes_host_python_paths(self) -> None:
        """子工具环境不得继承宿主Python的模块搜索路径。"""
        env = command_env(
            {},
            base_env={
                "PYTHONHOME": "宿主目录",
                "PYTHONPATH": "宿主模块",
                "__PYVENV_LAUNCHER__": "宿主启动器",
                "PATH": "保留路径",
            },
        )
        self.assertNotIn("PYTHONHOME", env)
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("__PYVENV_LAUNCHER__", env)

    def test_semgrep_normalization_and_blocking(self) -> None:
        """Semgrep发现应归一化，阻断级别发现应使检查失败。"""
        payload = {
            "results": [
                {
                    "check_id": "java.lang.security.audit",
                    "path": str(self.repo / "OrderService.java"),
                    "start": {"line": 10},
                    "end": {"line": 12},
                    "extra": {"severity": "ERROR", "message": "存在注入风险", "metadata": {"confidence": "HIGH"}},
                }
            ]
        }
        normalized = normalize_semgrep(payload, repo_root=self.repo)
        self.assertEqual("OrderService.java", normalized[0]["file"])
        self.assertEqual("ERROR", normalized[0]["severity"])

        completed = self._command_result(exit_code=1, stdout=json.dumps(payload))
        with mock.patch("adapters.f2_pr_selfcheck.semgrep_adapter.find_executable", return_value="semgrep"), mock.patch(
            "adapters.f2_pr_selfcheck.semgrep_adapter.run_command", return_value=completed
        ):
            result = run_semgrep(
                profile={
                    "semgrep": {
                        "configs": ["p/java"],
                        "targets": ["."],
                        "scan_mode": "configured-targets",
                        "blocking_severities": ["ERROR"],
                    }
                },
                repo_root=self.repo,
                raw_dir=self.raw_dir,
                run_dir=self.run_dir,
                changed_files=["OrderService.java"],
                env={},
            )
        self.assertEqual("failed", result["status"])
        self.assertTrue(result["evidence"][0]["path"].startswith("stages/f2-implementation-pr-selfcheck/raw/attempt-001/"))

    def test_secret_scan_does_not_persist_raw_value(self) -> None:
        """Secret扫描证据不得保存命中的敏感原文。"""
        source = self.repo / "application.properties"
        secret_value = "super-secret-value-123"
        source.write_text(f'password = "{secret_value}"\n', encoding="utf-8")
        result = scan_secrets(
            profile={
                "secret_scan": {
                    "scan_changed_files": True,
                    "exclude_dirs": [".git"],
                    "patterns": [{"id": "generic-secret", "regex": r'(?i)\bpassword\b\s*=\s*["\'][^"\']{8,}["\']'}],
                }
            },
            repo_root=self.repo,
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
            changed_files=["application.properties"],
        )
        self.assertEqual("failed", result["status"])
        evidence_file = self.run_dir / result["evidence"][0]["path"]
        self.assertTrue(evidence_file.exists())
        evidence_text = evidence_file.read_text(encoding="utf-8")
        self.assertNotIn(secret_value, evidence_text)
        self.assertIn("具体值已脱敏", evidence_text)

    def test_external_review_rejects_non_object_or_array(self) -> None:
        """外部评审文件顶层非法时必须返回not_run而不是抛出异常。"""
        review_file = self.root / "invalid-external-review.json"
        write_json(review_file, "invalid")
        result = import_external_review(
            pr_metadata={"title": "FEAT-10 订单修复", "body": "修复"},
            review_file=review_file,
            provider="coderabbit",
            config={
                "providers": ["coderabbit", "cnb-codebuddy"],
                "accepted_dispositions": ["resolved"],
                "closed_dispositions": ["resolved"],
                "cli": {"enabled": False},
            },
            repo_root=self.repo,
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
            env={},
        )
        self.assertEqual("not_run", result["status"])
        self.assertIn("顶层必须是对象或数组", result["payload"]["reason"])

    def test_coderabbit_cli_uses_configured_arguments(self) -> None:
        """CodeRabbit CLI参数必须来自配置，不在适配器内硬编码。"""
        completed = self._command_result(exit_code=0, stdout='{"comments": []}')
        with mock.patch("adapters.f2_pr_selfcheck.coderabbit_adapter.run_command", return_value=completed) as mocked:
            payload, reason, command, _ = run_coderabbit_cli(
                config={
                    "executable": "coderabbit",
                    "args": ["review", "--output-format", "json"],
                    "timeout_sec": 60,
                    "log": "coderabbit-command.log",
                },
                repo_root=self.repo,
                raw_dir=self.raw_dir,
                env={},
            )
        self.assertEqual({"comments": []}, payload)
        self.assertEqual("", reason)
        self.assertEqual("coderabbit", mocked.call_args.kwargs["executable"])
        self.assertEqual(["review", "--output-format", "json"], mocked.call_args.kwargs["args"])
        self.assertIsNotNone(command)

    def test_git_scope_records_run_relative_diff_path(self) -> None:
        """Git差异证据应写入运行目录内并记录正确的相对路径。"""
        def git(*args: str) -> str:
            completed = subprocess.run(
                ["git", *args],
                cwd=self.repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
            )
            return completed.stdout.strip()

        git("init")
        git("config", "user.email", "qualityflow@example.invalid")
        git("config", "user.name", "qualityflow-test")
        source = self.repo / "OrderService.java"
        source.write_text("class OrderService {}\n", encoding="utf-8")
        git("add", "OrderService.java")
        git("commit", "-m", "初始提交")
        base_commit = git("rev-parse", "HEAD")
        source.write_text("class OrderService { int version = 2; }\n", encoding="utf-8")

        result = capture_repository(
            repo=self.repo,
            base_commit=base_commit,
            head_commit=None,
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
            mode="local-diff",
        )
        self.assertEqual(["OrderService.java"], result["changedFiles"])
        self.assertTrue(result["diffPath"].startswith("stages/f2-implementation-pr-selfcheck/raw/attempt-001/"))
        self.assertTrue((self.run_dir / result["diffPath"]).exists())
        self.assertTrue((self.raw_dir / "git-scope.json").exists())

    def test_lint_baseline_allows_existing_issue_only(self) -> None:
        """已有Lint基线问题不应被判为新增问题。"""
        output = "src/App.vue\n  10:3  error  禁止使用any  no-explicit-any\n"
        fingerprint = parse_lint_issues(output)[0]
        baseline = self.root / "lint-baseline.json"
        write_json(baseline, {"issues": [fingerprint]})
        result = evaluate_lint(
            result=self._command_result(exit_code=1, stdout=output),
            baseline_file=baseline,
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
        )
        self.assertEqual("passed", result["status"])
        self.assertEqual(0, result["payload"]["newIssueCount"])

    def test_result_writer_blocks_unclosed_high_finding(self) -> None:
        """即使检查项通过，未关闭的高危发现也必须阻断G2。"""
        evidence_file = self.raw_dir / "scope-check.json"
        write_json(evidence_file, {"status": "passed"})
        manifest = {
            "run_id": "RUN-001",
            "change_id": "CHANGE-001",
            "module": "order-management",
            "commit": "abc1234",
            "working_tree": {"status": "dirty", "diff_hash": "diff123"},
            "environment": {"fingerprint": "env123"},
            "owners": {"author": "作者", "reviewer": "评审人"},
        }
        gate = {
            "checks": [
                {
                    "id": "SELF-001",
                    "required": True,
                    "severity": "blocking",
                    "source": "hybrid",
                }
            ]
        }
        check = make_check(
            "SELF-001",
            "passed",
            "范围检查通过",
            [
                {
                    "type": "scope-check",
                    "path": evidence_file.relative_to(self.run_dir).as_posix(),
                    "sha256": "test",
                    "redacted": False,
                    "description": "范围检查",
                }
            ],
            source="hybrid",
        )
        result = write_stage3_result(
            run_dir=self.run_dir,
            stage_dir=self.stage_dir,
            manifest=manifest,
            gate=gate,
            check_results=[check],
            all_findings=[{"source": "semgrep", "severity": "high", "status": "failed", "disposition": "pending"}],
            command_results=[],
            pr_review_payload=None,
            run_notes={"startedAt": "2026-11-24T10:00:00+08:00", "mode": "local-diff"},
        )
        self.assertEqual("block", result["outcome"])
        self.assertTrue((self.stage_dir / "gate-results.json").exists())
        self.assertTrue((self.stage_dir / "findings.json").exists())
        self.assertTrue((self.stage_dir / "failure-classification.json").exists())
        self.assertTrue((self.stage_dir / "result.md").exists())

    def test_result_writer_replaces_placeholder_decider(self) -> None:
        """初始化占位的“待指定”不能导致自动通过结果在最终校验中失败。"""
        evidence_file = self.raw_dir / "scope-check.json"
        write_json(evidence_file, {"status": "passed"})
        write_json(self.stage_dir / "result.json", {"decision": {"decided_by": "待指定"}})
        manifest = {
            "run_id": "RUN-001",
            "change_id": "CHANGE-001",
            "module": "order-management",
            "commit": "abc1234",
            "working_tree": {"status": "clean", "diff_hash": "clean"},
            "environment": {"fingerprint": "env123"},
            "owners": {"author": "作者", "reviewer": "评审人"},
        }
        gate = {
            "checks": [
                {
                    "id": "SELF-001",
                    "required": True,
                    "severity": "blocking",
                    "source": "hybrid",
                }
            ]
        }
        check = make_check(
            "SELF-001",
            "passed",
            "范围检查通过",
            [
                {
                    "type": "scope-check",
                    "path": evidence_file.relative_to(self.run_dir).as_posix(),
                    "sha256": "test",
                    "redacted": False,
                    "description": "范围检查",
                }
            ],
            source="hybrid",
        )
        result = write_stage3_result(
            run_dir=self.run_dir,
            stage_dir=self.stage_dir,
            manifest=manifest,
            gate=gate,
            check_results=[check],
            all_findings=[],
            command_results=[],
            pr_review_payload=None,
            run_notes={"startedAt": "2026-11-24T10:00:00+08:00", "mode": "local-diff"},
        )
        self.assertEqual("pass", result["outcome"])
        self.assertEqual("阶段3自动检查器", result["decision"]["decided_by"])

    def test_self_review_rejects_non_object(self) -> None:
        """人工自审顶层不是对象时必须失败而不是抛出异常。"""
        review_file = self.root / "invalid-self-review.json"
        write_json(review_file, [{"id": "REQ", "result": "passed", "note": "无效结构"}])
        result = validate_self_review(
            review_file=review_file,
            required_ids=["REQ"],
            allow_not_applicable=True,
            stage_dir=self.stage_dir,
            run_dir=self.run_dir,
        )
        self.assertEqual("failed", result["status"])
        self.assertIn("顶层必须是对象", result["message"])

    def test_scope_allows_order_path_with_requirement(self) -> None:
        """允许路径且存在需求编号时，范围检查应通过。"""
        profile = {
            "repository": {"requirement_id_pattern": r"FEAT-\d+"},
            "scope": {
                "allowed_paths": ["ruoyi-prop/src/main/java/com/ruoyi/prop/order/**"],
                "forbidden_paths": ["sql/**"],
                "allow_empty_diff": False,
                "require_requirement_id": True,
            },
        }
        result = check_scope(
            profile=profile,
            changed_files=["ruoyi-prop/src/main/java/com/ruoyi/prop/order/OrderService.java"],
            pr_metadata={"title": "FEAT-10 订单修复", "body": "更新订单规则"},
            mode="local-diff",
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
        )
        self.assertEqual("passed", result["status"])
        self.assertEqual(["FEAT-10"], result["requirement_ids"])

    def test_scope_rejects_forbidden_path(self) -> None:
        """命中禁止路径时，范围检查必须失败。"""
        profile = {
            "repository": {"requirement_id_pattern": r"FEAT-\d+"},
            "scope": {
                "allowed_paths": ["ruoyi-prop/src/main/java/com/ruoyi/prop/order/**", "sql/**"],
                "forbidden_paths": ["sql/**"],
                "allow_empty_diff": False,
                "require_requirement_id": True,
            },
        }
        result = check_scope(
            profile=profile,
            changed_files=["sql/change.sql"],
            pr_metadata={"title": "FEAT-10 订单修复", "body": "更新订单规则"},
            mode="local-diff",
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
        )
        self.assertEqual("failed", result["status"])
        self.assertTrue(any("禁止路径" in item["message"] for item in result["findings"]))

    def test_architecture_checks_controller_and_forbidden_dependency(self) -> None:
        """架构检查应验证必需Controller且拒绝质量引擎逆向依赖。"""
        controller = self.repo / "ruoyi-admin/src/main/java/com/ruoyi/web/controller/prop/PropOrderController.java"
        controller.parent.mkdir(parents=True)
        controller.write_text("class PropOrderController {}\n", encoding="utf-8")
        changed = self.repo / "ruoyi-prop/src/main/java/com/ruoyi/prop/order/OrderService.java"
        changed.parent.mkdir(parents=True)
        changed.write_text("package com.ruoyi.prop.order;\nclass OrderService {}\n", encoding="utf-8")
        profile = {
            "scope": {
                "allowed_paths": ["ruoyi-prop/src/main/java/com/ruoyi/prop/order/**"],
                "forbidden_paths": ["sql/**"],
            },
            "architecture": {
                "forbidden_import_terms": ["qualityflow"],
                "required_controller_paths": ["ruoyi-admin/src/main/java/com/ruoyi/web/controller/prop/PropOrderController.java"],
            },
        }
        passed = run_architecture_check(
            profile=profile,
            repo_root=self.repo,
            changed_files=["ruoyi-prop/src/main/java/com/ruoyi/prop/order/OrderService.java"],
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
        )
        self.assertEqual("passed", passed["status"])

        changed.write_text("import qualityflow.adapters;\nclass OrderService {}\n", encoding="utf-8")
        failed = run_architecture_check(
            profile=profile,
            repo_root=self.repo,
            changed_files=["ruoyi-prop/src/main/java/com/ruoyi/prop/order/OrderService.java"],
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
        )
        self.assertEqual("failed", failed["status"])

    def test_scope_rejects_unexpected_remote(self) -> None:
        """Git远端与阶段3配置不一致时必须阻断。"""
        profile = {
            "repository": {"requirement_id_pattern": r"FEAT-\d+", "expected_remote_host": "cnb.cool"},
            "scope": {
                "allowed_paths": ["ruoyi-prop/src/main/java/com/ruoyi/prop/order/**"],
                "forbidden_paths": ["sql/**"],
                "allow_empty_diff": False,
                "require_requirement_id": True,
            },
        }
        result = check_scope(
            profile=profile,
            changed_files=["ruoyi-prop/src/main/java/com/ruoyi/prop/order/OrderService.java"],
            pr_metadata={"title": "FEAT-10 订单修复", "body": "更新订单规则"},
            mode="local-diff",
            raw_dir=self.raw_dir,
            run_dir=self.run_dir,
            remote_urls=["https://github.com/example/repo.git"],
        )
        self.assertEqual("failed", result["status"])
        self.assertTrue(any("Git远端" in item["message"] for item in result["findings"]))

    def test_self_review_accepts_complete_record(self) -> None:
        """完整且无未关闭发现的PR自审记录应通过。"""
        review_file = self.root / "self-review.json"
        write_json(
            review_file,
            {
                "schema_version": "1.0",
                "reviewer": "张树旸",
                "reviewed_at": "2026-11-24T10:00:00+08:00",
                "checklist": [{"id": "REQ", "result": "passed", "note": "需求已追溯"}],
                "findings": [],
            },
        )
        result = validate_self_review(
            review_file=review_file,
            required_ids=["REQ"],
            allow_not_applicable=True,
            stage_dir=self.stage_dir,
            run_dir=self.run_dir,
        )
        self.assertEqual("passed", result["status"])
        self.assertTrue((self.stage_dir / "self-review.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)