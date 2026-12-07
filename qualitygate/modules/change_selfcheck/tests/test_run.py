import importlib.util
import argparse
import json
import unittest
from unittest.mock import patch
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "run.py"
SPEC = importlib.util.spec_from_file_location("change_selfcheck", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ChangeSelfcheckTests(unittest.TestCase):
    def test_changed_paths_keep_non_ascii_characters(self):
        import subprocess
        import tempfile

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

            self.assertEqual(MODULE.changed_files(repo, base, None, "local-diff"), ["docs/日本語/README.md"])

    def test_semgrep_blocks_configured_severity_without_storing_source_snippets(self):
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            source = repo / "sample.py"
            source.write_text("dangerous()\n", encoding="utf-8")
            output = root / "out"
            raw = output / "raw"
            raw.mkdir(parents=True)
            semgrep_json = json.dumps({"results": [{
                "check_id": "python.test.rule",
                "path": str(source),
                "start": {"line": 1},
                "extra": {"severity": "ERROR", "message": "命中测试规则", "lines": "不应落盘的源码片段"},
            }], "errors": []})
            with patch.object(MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, semgrep_json, "")):
                result = MODULE.run_semgrep({"executable": ["python", "-c", "from semgrep import main"], "config": "test-rule.yml", "blocking_severities": ["ERROR"]}, repo, ["sample.py"], raw, output)
            self.assertEqual(result["status"], "failed")
            evidence = (output / "semgrep-scan.json").read_text(encoding="utf-8")
            self.assertIn("python.test.rule", evidence)
            self.assertNotIn("不应落盘的源码片段", evidence)

    def test_semgrep_warning_is_nonblocking_when_only_errors_are_configured(self):
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            (repo / "sample.py").write_text("value = 1\n", encoding="utf-8")
            output = root / "out"
            raw = output / "raw"
            raw.mkdir(parents=True)
            semgrep_json = json.dumps({"results": [{
                "check_id": "python.test.warning",
                "path": "sample.py",
                "start": {"line": 1},
                "extra": {"severity": "WARNING", "message": "提醒"},
            }], "errors": []})
            with patch.object(MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, semgrep_json, "")):
                result = MODULE.run_semgrep({"executable": "semgrep", "config": "test-rule.yml", "blocking_severities": ["ERROR"]}, repo, ["sample.py"], raw, output)
            self.assertEqual(result["status"], "passed")

    def test_path_match_supports_generic_globs(self):
        self.assertTrue(MODULE.matches("src/orders/service.py", ["src/**"]))
        self.assertTrue(MODULE.matches("secrets/dev.key", ["**/*.key"]))
        self.assertFalse(MODULE.matches("docs/guide.md", ["src/**"]))

    def test_check_result_preserves_gate_semantics(self):
        result = MODULE.check_result("BUILD", "构建", "error", True, "执行器不可用")
        self.assertEqual(result["status"], "error")
        self.assertTrue(result["required"])
        self.assertEqual(result["severity"], "blocking")

    def test_fingerprint_does_not_change_without_repository_mutation(self):
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            (repo / "source.txt").write_text("base\n", encoding="utf-8")
            subprocess.run(["git", "add", "source.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, check=True)
            base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
            (repo / "source.txt").write_text("change\n", encoding="utf-8")
            before = MODULE.fingerprint(repo, base)
            after = MODULE.fingerprint(repo, base)
            self.assertEqual(before, after)
            (repo / "new.txt").write_text("untracked\n", encoding="utf-8")
            self.assertNotEqual(after, MODULE.fingerprint(repo, base))

    def test_full_run_needs_no_upstream_qualityflow_state(self):
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            (repo / "source.py").write_text("base = True\n", encoding="utf-8")
            subprocess.run(["git", "add", "source.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, check=True)
            base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
            (repo / "source.py").write_text("changed = True\n", encoding="utf-8")
            config = root / "config.json"
            config.write_text(json.dumps({
                "module": "test-module",
                "scope": {"allowed_paths": ["*.py"], "forbidden_paths": []},
                "commands": [],
                "semgrep": {"enabled": False},
                "secret_scan": {"extensions": [".py"], "patterns": [{"id": "private-key", "regex": "PRIVATE KEY"}]},
                "architecture": {"enabled": False},
                "self_review": {"required": True, "required_ids": ["SCOPE"], "allow_not_applicable": False},
            }), encoding="utf-8")
            review = root / "review.json"
            review.write_text(json.dumps({"reviewer": "reviewer", "checklist": [{"id": "SCOPE", "result": "passed"}], "findings": []}), encoding="utf-8")
            output = root / "out"
            args = argparse.Namespace(config=str(config), repo_root=str(repo), output_dir=str(output), base_ref=base, head_ref=None, mode="local-diff", change_id="TEST-1", review_file=str(review), external_review_file=None)
            self.assertEqual(MODULE.run(args), 0)
            result = json.loads((output / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["outcome"], "pass")
            self.assertEqual(result["scope"], "standalone-change-selfcheck")
            self.assertTrue((output / "result.md").is_file())


if __name__ == "__main__":
    unittest.main()
