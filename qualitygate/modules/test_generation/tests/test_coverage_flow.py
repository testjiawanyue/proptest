import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from catalog import validate_catalog
from plan_suite import plan
from run_suite import run_suite
from verify_coverage import _guess_layer, verify


class CoverageFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name)
        (self.repo / "docs").mkdir()
        (self.repo / "src").mkdir()
        (self.repo / "run").mkdir()
        (self.repo / "docs" / "spec.md").write_text("REQ-1 规范化输入", encoding="utf-8")
        (self.repo / "src" / "target.mjs").write_text("export const normalize = value => value.trim();\n", encoding="utf-8")
        self.catalog = self.repo / "run" / "requirement-catalog.json"
        self.suite = self.repo / "run" / "suite-profile.json"
        self.evidence = self.repo / "run" / "execution-evidence.json"
        self.catalog.write_text(json.dumps({
            "schema_version": "1.0",
            "project": {"id": "demo"},
            "module": {"id": "DEMO"},
            "status": "approved",
            "requirement_sources": [{"kind": "spec", "path": "docs/spec.md", "requirement_ids": ["REQ-1"]}],
            "implementation_sources": [{"kind": "source", "path": "src/target.mjs"}],
            "existing_test_sources": [],
            "project_conventions": [],
            "test_points": [{
                "id": "TP-DEMO-001",
                "title": "合法输入被规范化",
                "risk_level": "P2",
                "disposition": "automated",
                "requirement_ids": ["REQ-1"],
                "expected_results": [{"id": "OR-DEMO-001", "description": "首尾空白被移除"}],
                "recommended_layers": ["unit"],
                "verification": {"unit": {
                    "case_id": "UT-TP-DEMO-001",
                    "title": "合法输入去除首尾空白",
                    "assertion_ids": ["OR-DEMO-001"],
                    "arrange": ["const input = '  abc  ';"],
                    "act": "const actual = target.normalize(input);",
                    "assert": ["assert.equal(actual, 'abc');"],
                }},
            }],
        }, ensure_ascii=False), encoding="utf-8")
        suite_profile = {
            "project": {"id": "demo"},
            "layers": {
                "unit": {
                    "test_depth": "unit-isolated",
                    "profile": {
                        "framework": "node-test",
                        "target_module": "../../src/target.mjs",
                        "output_file": "tests/generated/demo.test.mjs",
                    },
                },
            },
        }
        self.suite.write_text(json.dumps(suite_profile, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_catalog_plan_generate_and_verify_coverage(self):
        validate_catalog(json.loads(self.catalog.read_text(encoding="utf-8")), self.repo, require_approved=True)
        plan(self.catalog, self.suite, self.repo, self.repo / "run" / "suite")
        run_suite(self.repo / "run" / "suite" / "suite-manifest.json")
        generated = self.repo / "tests" / "generated" / "demo.test.mjs"
        self.assertIn("assert.equal(actual, 'abc');", generated.read_text(encoding="utf-8"))

        coverage_dir = self.repo / "run" / "coverage"
        unverified = verify(
            self.catalog,
            self.repo / "run" / "suite" / "coverage-matrix.json",
            self.repo,
            coverage_dir,
        )
        self.assertEqual(unverified["verdict"], "not-executed")

        evidence_file = self.repo / "run" / "unit-evidence.txt"
        evidence_file.write_text("node --test: passed", encoding="utf-8")
        self.evidence.write_text(json.dumps({"schema_version": "1.0", "results": [{
            "layer": "unit",
            "case_id": "UT-TP-DEMO-001",
            "test_point_ids": ["TP-DEMO-001"],
            "assertion_ids": ["OR-DEMO-001"],
            "status": "passed",
            "evidence": [{"kind": "node-test-log", "path": "unit-evidence.txt"}],
        }]}), encoding="utf-8")
        report = verify(
            self.catalog,
            self.repo / "run" / "suite" / "coverage-matrix.json",
            self.repo,
            coverage_dir,
            self.evidence,
            require_execution=True,
        )
        self.assertEqual(report["verdict"], "passed")
        layer_result = report["layer_assignments"][0]
        self.assertEqual(layer_result["test_depth"], "unit-isolated")
        self.assertEqual(layer_result["assertion_ids"], ["OR-DEMO-001"])

    def test_invalid_layer_profile_is_rejected_at_planning_time(self):
        validate_catalog(json.loads(self.catalog.read_text(encoding="utf-8")), self.repo, require_approved=True)
        bad_suite = self.repo / "run" / "bad-suite-profile.json"
        bad_suite.write_text(json.dumps({
            "project": {"id": "demo"},
            "layers": {
                "unit": {"profile": {
                    "framework": "node-test",
                    "target_module": "../../src/target.mjs",
                    "output_file": "tests/generated/demo.test.mjs",
                }},
                "contract": {"profile": {
                    "framework": "node-test-fetch",
                    "output_file": "tests/generated/contract.test.mjs",
                }},
            },
        }), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "base_url"):
            plan(self.catalog, bad_suite, self.repo, self.repo / "run" / "bad-suite")

    def test_wrong_oracle_evidence_is_blocked(self):
        plan(self.catalog, self.suite, self.repo, self.repo / "run" / "wrong-oracle-suite", force=True)
        run_suite(self.repo / "run" / "wrong-oracle-suite" / "suite-manifest.json", force=True)
        artifact = self.repo / "run" / "wrong-oracle.txt"
        artifact.write_text("unexpected oracle", encoding="utf-8")
        evidence = self.repo / "run" / "wrong-oracle-evidence.json"
        evidence.write_text(json.dumps({"schema_version": "1.0", "results": [{
            "layer": "unit",
            "case_id": "UT-TP-DEMO-001",
            "test_point_ids": ["TP-DEMO-001"],
            "assertion_ids": ["OR-WRONG"],
            "status": "passed",
            "evidence": [{"kind": "log", "path": "wrong-oracle.txt"}],
        }]}), encoding="utf-8")
        report = verify(
            self.catalog,
            self.repo / "run" / "wrong-oracle-suite" / "coverage-matrix.json",
            self.repo,
            self.repo / "run" / "wrong-oracle-coverage",
            evidence,
        )
        self.assertEqual(report["verdict"], "blocked")
        self.assertIn("Oracle", report["test_points"][0]["layers"][0]["reason"])

    def test_junit_layer_is_inferred_from_case_id_prefix(self):
        self.assertEqual(_guess_layer(Path("target/surefire-reports/TEST-1.xml"), "com.demo.IT_TP_DEMO_001.test_it_tp_demo_001"), "integration")

    def test_resilience_profile_requires_real_isolation_and_cleanup_at_planning(self):
        bad_suite = self.repo / "run" / "unsafe-resilience-profile.json"
        bad_suite.write_text(json.dumps({
            "project": {"id": "demo"},
            "layers": {
                "unit": {
                    "profile": {
                        "framework": "node-test",
                        "target_module": "../../src/target.mjs",
                        "output_file": "tests/generated/demo.test.mjs",
                    },
                },
                "resilience": {
                    "profile": {
                        "framework": "node-test",
                        "output_file": "tests/generated/resilience.test.mjs",
                        "safety": {"environment": "local", "production": False, "data_isolated": True, "cleanup": ["// TODO: 补充清理"]},
                    },
                },
            },
        }), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "真实清理"):
            plan(self.catalog, bad_suite, self.repo, self.repo / "run" / "unsafe-resilience-suite")

    def test_requirement_source_change_after_planning_is_drift(self):
        plan(self.catalog, self.suite, self.repo, self.repo / "run" / "drift-suite", force=True)
        run_suite(self.repo / "run" / "drift-suite" / "suite-manifest.json", force=True)
        with (self.repo / "docs" / "spec.md").open("a", encoding="utf-8") as stream:
            stream.write("\nREQ-1 changed after planning")
        with self.assertRaisesRegex(ValueError, "来源"):
            verify(
                self.catalog,
                self.repo / "run" / "drift-suite" / "coverage-matrix.json",
                self.repo,
                self.repo / "run" / "drift-coverage",
            )

    def test_suite_plans_and_generates_all_five_layers(self):
        catalog = {
            "schema_version": "1.0",
            "project": {"id": "demo"},
            "module": {"id": "DEMO"},
            "status": "approved",
            "requirement_sources": [{"kind": "spec", "path": "docs/spec.md", "requirement_ids": ["REQ-1"]}],
            "implementation_sources": [{"kind": "source", "path": "src/target.mjs"}],
            "test_points": [{
                "id": "TP-DEMO-ALL-001",
                "title": "同一业务 Oracle 可在五个层级追踪",
                "risk_level": "P1",
                "requirement_ids": ["REQ-1"],
                "expected_results": [{"id": "OR-DEMO-ALL-001", "description": "结果符合需求"}],
                "recommended_layers": ["unit", "contract", "integration", "e2e", "resilience"],
                "verification": {
                    "unit": {"title": "单元断言", "assertion_ids": ["OR-DEMO-ALL-001"], "arrange": ["const input = 'ok';"], "act": "const actual = input;", "assert": ["assert.equal(actual, 'ok');"]},
                    "contract": {"title": "契约断言", "assertion_ids": ["OR-DEMO-ALL-001"], "method": "GET", "path": "/items/1", "expected_status": 200, "response_json": True, "assertions": ["assert.equal(actual.status, 'ok');"]},
                    "integration": {"title": "集成断言", "assertion_ids": ["OR-DEMO-ALL-001"], "arrange": ["var input = \"ok\";"], "act": "var actual = input;", "assert": ["assertEquals(\"ok\", actual);"]},
                    "e2e": {"title": "页面断言", "assertion_ids": ["OR-DEMO-ALL-001"], "setup": ["await page.goto('/items/1');"], "steps": ["await page.getByText('查看').click();"], "assertions": ["await expect(page.getByText('ok')).toBeVisible();"]},
                    "resilience": {"title": "重放断言", "assertion_ids": ["OR-DEMO-ALL-001"], "arrange": ["const count = 1;"], "act": ["await replayOnce();"], "assert": ["assert.equal(count, 1);"]},
                },
            }],
        }
        all_catalog = self.repo / "run" / "all-catalog.json"
        all_suite_path = self.repo / "run" / "all-suite-profile.json"
        all_catalog.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        all_suite = {
            "project": {"id": "demo"},
            "layers": {
                "unit": {"test_depth": "unit-isolated", "profile": {"framework": "node-test", "target_module": "../../src/target.mjs", "output_file": "tests/generated/all-unit.test.mjs"}},
                "contract": {"test_depth": "http-contract", "profile": {"framework": "node-test-fetch", "base_url": "http://127.0.0.1:8080", "output_file": "tests/generated/all-contract.test.mjs"}},
                "integration": {"test_depth": "controller-mock-service", "profile": {"framework": "java-spring-junit5", "spring_boot_test": False, "package": "generated", "test_class": "AllIntegrationTest", "output_file": "src/test/java/generated/AllIntegrationTest.java"}},
                "e2e": {"test_depth": "full-system-e2e", "profile": {"framework": "playwright-test", "base_url": "http://127.0.0.1:8090", "output_file": "tests/e2e/generated/all.spec.ts"}},
                "resilience": {"test_depth": "api-retry", "profile": {"framework": "node-test", "output_file": "tests/generated/all-resilience.test.mjs", "safety": {"environment": "local-test-only", "production": False, "data_isolated": True, "cleanup": ["await cleanupTestData();"]}}},
            },
        }
        all_suite_path.write_text(json.dumps(all_suite, ensure_ascii=False), encoding="utf-8")
        out_dir = self.repo / "run" / "all-suite"
        plan(all_catalog, all_suite_path, self.repo, out_dir)
        result = run_suite(out_dir / "suite-manifest.json")
        self.assertEqual(result["total"], 5)
        self.assertTrue(all(item["output_sha256"] for item in result["results"]))
        coverage = verify(all_catalog, out_dir / "coverage-matrix.json", self.repo, self.repo / "run" / "all-coverage")
        self.assertEqual(coverage["verdict"], "not-executed")
        self.assertEqual(len(coverage["layer_assignments"]), 5)

if __name__ == "__main__":
    unittest.main()
