import importlib.util
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "review_gate.py"
SPEC = importlib.util.spec_from_file_location("review_gate", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class IndependentReviewGateTests(unittest.TestCase):
    def test_changed_paths_keep_non_ascii_characters(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "--allow-empty", "-qm", "base"], cwd=repo, check=True)
            base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
            path = repo / "docs" / "日本語" / "README.md"
            path.parent.mkdir(parents=True)
            path.write_text("证据\n", encoding="utf-8")
            subprocess.run(["git", "add", str(path)], cwd=repo, check=True)

            files = MODULE.list_changed_files(repo, base, None, "local-diff")

            self.assertEqual(files, ["docs/日本語/README.md"])

    def test_codeql_sarif_error_finding_blocks_admission(self):
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            output = root / "out"
            raw = output / "raw"
            raw.mkdir(parents=True)
            sarif = {
                "version": "2.1.0",
                "runs": [{
                    "tool": {"driver": {"rules": [{
                        "id": "java/sql-injection",
                        "properties": {"problem.severity": "error", "security-severity": "8.8"},
                    }]}},
                    "invocations": [{"executionSuccessful": True}],
                    "results": [{
                        "ruleId": "java/sql-injection",
                        "level": "warning",
                        "message": {"text": "检测到不安全数据流"},
                        "locations": [{"physicalLocation": {"artifactLocation": {"uri": "src/Unsafe.java"}, "region": {"startLine": 12}}}],
                    }],
                }],
            }

            def fake_codeql(argv, **kwargs):
                if argv[1:3] == ["database", "analyze"]:
                    sarif_arg = next(value for value in argv if value.startswith("--output="))
                    Path(sarif_arg.split("=", 1)[1]).write_text(json.dumps(sarif), encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0, "", "")

            with patch.object(MODULE.subprocess, "run", side_effect=fake_codeql):
                result, command = MODULE.run_codeql({
                    "executable": "codeql", "language": "java", "source_root": str(repo),
                    "query": "codeql/java-queries:codeql-suites/java-security-extended.qls",
                    "blocking_levels": ["error"], "blocking_security_severity": 7.0, "timeout_sec": 30,
                }, repo, raw, output)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(command["findings"], 1)
            findings = json.loads((output / "codeql-findings.json").read_text(encoding="utf-8"))
            self.assertEqual(findings["findings"][0]["path"], "src/Unsafe.java")
            self.assertEqual(findings["findings"][0]["line"], 12)
            self.assertEqual(findings["findings"][0]["security_severity"], 8.8)

    def test_codeql_findings_are_scoped_to_changed_files(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            output = root / "out"
            raw = output / "raw"
            raw.mkdir(parents=True)
            sarif = {
                "version": "2.1.0",
                "runs": [{
                    "tool": {"driver": {"rules": [
                        {"id": "java/path-injection", "properties": {"problem.severity": "error", "security-severity": "7.5"}},
                        {"id": "java/log-injection", "properties": {"problem.severity": "warning", "security-severity": "3.0"}},
                    ]}},
                    "invocations": [{"executionSuccessful": True}],
                    "results": [
                        {"ruleId": "java/path-injection", "level": "warning", "locations": [{"physicalLocation": {"artifactLocation": {"uri": "src/Baseline.java"}, "region": {"startLine": 3}}}]},
                        {"ruleId": "java/log-injection", "level": "warning", "locations": [{"physicalLocation": {"artifactLocation": {"uri": "src/Changed.java"}, "region": {"startLine": 8}}}]},
                    ],
                }],
            }

            def fake_codeql(argv, **kwargs):
                if argv[1:3] == ["database", "analyze"]:
                    sarif_arg = next(value for value in argv if value.startswith("--output="))
                    Path(sarif_arg.split("=", 1)[1]).write_text(json.dumps(sarif), encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0, "", "")

            with patch.object(MODULE.subprocess, "run", side_effect=fake_codeql):
                result, command = MODULE.run_codeql({
                    "executable": "codeql", "language": "java", "source_root": str(repo),
                    "query": "codeql/java-queries:codeql-suites/java-security-extended.qls",
                    "blocking_levels": ["error"], "blocking_security_severity": 7.0, "timeout_sec": 30,
                }, repo, raw, output, changed_files={"src/Changed.java"})

            self.assertEqual(result["status"], "passed")
            self.assertEqual(command["findings"], 1)
            payload = json.loads((output / "codeql-findings.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["total_sarif_findings"], 2)
            self.assertEqual(payload["changed_file_count"], 1)
            self.assertEqual(len(payload["findings"]), 1)
            self.assertEqual(payload["findings"][0]["path"], "src/Changed.java")

    def test_codeql_blocks_when_dataflow_touches_changed_file(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            output = root / "out"
            raw = output / "raw"
            raw.mkdir(parents=True)
            sarif = {
                "version": "2.1.0",
                "runs": [{
                    "tool": {"driver": {"rules": [
                        {"id": "java/sql-injection", "properties": {"problem.severity": "error", "security-severity": "8.8"}},
                    ]}},
                    "invocations": [{"executionSuccessful": True}],
                    "results": [{
                        "ruleId": "java/sql-injection",
                        "level": "warning",
                        "locations": [{"physicalLocation": {"artifactLocation": {"uri": "src/OldSink.java"}, "region": {"startLine": 20}}}],
                        "codeFlows": [{"threadFlows": [{"locations": [{
                            "location": {"physicalLocation": {"artifactLocation": {"uri": "src/ChangedSource.java"}, "region": {"startLine": 5}}},
                        }]}]}],
                    }],
                }],
            }

            def fake_codeql(argv, **kwargs):
                if argv[1:3] == ["database", "analyze"]:
                    sarif_arg = next(value for value in argv if value.startswith("--output="))
                    Path(sarif_arg.split("=", 1)[1]).write_text(json.dumps(sarif), encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0, "", "")

            with patch.object(MODULE.subprocess, "run", side_effect=fake_codeql):
                result, command = MODULE.run_codeql({
                    "executable": "codeql", "language": "java", "source_root": str(repo),
                    "query": "codeql/java-queries:codeql-suites/java-security-extended.qls",
                    "blocking_levels": ["error"], "blocking_security_severity": 7.0, "timeout_sec": 30,
                }, repo, raw, output, changed_files={"src/ChangedSource.java"})

            self.assertEqual(result["status"], "failed")
            self.assertEqual(command["findings"], 1)

    def test_reviewer_must_be_independent_and_all_items_need_basis(self):
        payload = {
            "schema_version": "1.0", "reviewer": "author", "author": "author",
            "reviewed_at": "2026-11-27T12:00:00+08:00",
            "checklist": [{"id": "DESIGN", "result": "passed", "note": ""}], "findings": [],
        }
        errors, normalized, findings = MODULE.validate_checklist(payload, expected_reviewer="author", author="author", required_ids=["DESIGN"], allow_na=False)
        self.assertTrue(any("不能是实现作者" in error for error in errors))
        self.assertTrue(any("缺少依据" in error for error in errors))
        self.assertEqual(findings, [])
        self.assertEqual(normalized[0]["status"], "failed")

    def test_open_high_finding_blocks_review(self):
        payload = {
            "schema_version": "1.0", "reviewer": "reviewer", "author": "author",
            "reviewed_at": "2026-11-27T12:00:00+08:00",
            "checklist": [{"id": "SECURITY", "result": "passed", "note": "已检查"}],
            "findings": [{"id": "F-1", "severity": "high", "disposition": "open", "owner": "dev", "due_at": "2026-12-01", "description": "风险"}],
        }
        errors, _, findings = MODULE.validate_checklist(payload, expected_reviewer="reviewer", author="author", required_ids=["SECURITY"], allow_na=False)
        self.assertTrue(any("未关闭的高危发现" in error for error in errors))
        self.assertEqual(findings[0]["severity"], "high")

    def test_conditional_decision_requires_unexpired_exception(self):
        expires = (datetime.now(timezone.utc) + timedelta(days=2)).astimezone().isoformat()
        payload = {
            "schema_version": "1.0", "reviewer": "reviewer", "approver": "approver",
            "decided_at": "2026-11-27T12:00:00+08:00", "decision": "conditional",
            "merge_recommendation": "有条件准入", "rationale": "风险可控",
            "conditions": ["补齐监控"], "residual_risks": ["短期缺少告警"],
            "exception_id": "EX-1", "expires_at": expires,
        }
        errors, outcome, _ = MODULE.validate_decision(payload, reviewer="reviewer", author="author", approver="approver")
        self.assertEqual(errors, [])
        self.assertEqual(outcome, "conditional")

    def test_standalone_run_has_no_upstream_stage_dependency(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            (repo / "src.txt").write_text("base\n", encoding="utf-8")
            subprocess.run(["git", "add", "src.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, check=True)
            base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
            (repo / "src.txt").write_text("reviewed change\n", encoding="utf-8")
            config = root / "config.json"
            config.write_text(json.dumps({"scope": {"require_changes": True, "allowed_paths": ["*.txt"], "forbidden_paths": []}, "review": {"required_check_ids": ["DESIGN"], "allow_not_applicable": False}, "automated_checks": []}), encoding="utf-8")
            checklist = root / "checklist.json"
            checklist.write_text(json.dumps({"schema_version": "1.0", "reviewer": "reviewer", "author": "author", "reviewed_at": "2026-11-27T12:00:00+08:00", "checklist": [{"id": "DESIGN", "result": "passed", "note": "已独立审核"}], "findings": []}), encoding="utf-8")
            decision = root / "decision.json"
            decision.write_text(json.dumps({"schema_version": "1.0", "reviewer": "reviewer", "approver": "approver", "decided_at": "2026-11-27T12:00:00+08:00", "decision": "allow", "merge_recommendation": "允许合并", "rationale": "所有检查通过", "conditions": [], "residual_risks": []}), encoding="utf-8")
            args = type("Args", (), {"repo_root": str(repo), "config": str(config), "output_dir": str(root / "out"), "mode": "local-diff", "head_ref": None, "base_ref": base, "author": "author", "reviewer": "reviewer", "approver": "approver", "checklist": str(checklist), "decision": str(decision), "change_id": "TEST-1", "run_id": "RUN-1"})()
            self.assertEqual(MODULE.execute(args), 0)
            result = json.loads((root / "out" / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["outcome"], "pass")
            self.assertEqual(result["scope"], "standalone-independent-review-and-admission")
            self.assertTrue((root / "out" / "review-report.md").is_file())


if __name__ == "__main__":
    unittest.main()
