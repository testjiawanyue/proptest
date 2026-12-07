import importlib.util
import argparse
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "generate.py"
SPEC = importlib.util.spec_from_file_location("test_generator", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class UnitGeneratorTests(unittest.TestCase):
    def test_java_render_produces_asserting_test_and_disabled_scaffold(self):
        request = {
            "profile": {"framework": "java-junit5", "package": "example", "target_class": "Service", "test_class": "ServiceGeneratedTest", "imports": []},
            "cases": [
                {"id": "UT-1", "requirement_ids": ["REQ-1"], "method_name": "works", "title": "有效行为", "arrange": ["var input = 1;"], "act": "var actual = input + 1;", "assert": ["assertEquals(2, actual);"]},
                {"id": "UT-2", "requirement_ids": ["REQ-2"], "title": "待补充", "arrange": [], "act": "", "assert": []},
            ],
        }
        source, cases = MODULE.generator_for("unit").render(request)
        self.assertIn("assertEquals(2, actual);", source)
        self.assertIn("Assumptions.assumeTrue(false", source)
        self.assertEqual([item["status"] for item in cases], ["generated", "scaffolded-disabled"])

    def test_node_render_uses_node_test_and_assert(self):
        request = {
            "profile": {"framework": "node-test", "target_module": "../src/state.mjs"},
            "cases": [{"id": "UT-1", "requirement_ids": ["REQ-1"], "title": "状态不变", "arrange": ["const state = true;"], "act": "const actual = state;", "assert": ["assert.equal(actual, true);"]}],
        }
        source, cases = MODULE.generator_for("unit").render(request)
        self.assertIn("import test from 'node:test';", source)
        self.assertIn("assert.equal(actual, true);", source)
        self.assertEqual(cases[0]["status"], "generated")

    def test_source_collection_rejects_paths_outside_project(self):
        with self.assertRaises(ValueError):
            MODULE.collect_sources({"requirement_sources": [{"path": "../secret.md"}]}, Path("E:/project"))

    def test_authorized_source_root_allows_only_requirement_documents(self):
        with tempfile.TemporaryDirectory() as workspace:
            root = Path(workspace)
            repo = root / "service"
            (repo / "src").mkdir(parents=True)
            (root / "spec").mkdir()
            (root / "spec" / "spec.md").write_text("REQ-1: normalize input", encoding="utf-8")
            (repo / "src" / "target.mjs").write_text("export const x = 1;", encoding="utf-8")
            request = {
                "source_roots": [{"path": "..", "purpose": "需求工作区"}],
                "requirement_sources": [{"kind": "spec", "path": "../spec/spec.md", "requirement_ids": ["REQ-1"]}],
                "implementation_sources": [{"kind": "source", "path": "src/target.mjs"}],
            }
            records = MODULE.collect_sources(request, repo)
            self.assertTrue(records[0]["outside_repo"])
            self.assertEqual(records[0]["sha256"], MODULE.sha256(root / "spec" / "spec.md"))
            request["implementation_sources"][0]["path"] = "../spec/implementation.mjs"
            with self.assertRaisesRegex(ValueError, "implementation_sources"):
                MODULE.collect_sources(request, repo)

    def test_generate_writes_test_file_and_source_hash_report(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            (repo / "docs").mkdir()
            (repo / "src").mkdir()
            (repo / "docs" / "spec.md").write_text("REQ-1: returns the normalized value", encoding="utf-8")
            (repo / "src" / "target.mjs").write_text("export const normalize = value => value.trim();\n", encoding="utf-8")
            request = {
                "project": {"id": "test-project"},
                "module": {"id": "test-module"},
                "requirement_sources": [{"kind": "spec", "path": "docs/spec.md", "requirement_ids": ["REQ-1"]}],
                "implementation_sources": [{"kind": "source", "path": "src/target.mjs"}],
                "existing_test_sources": [],
                "project_conventions": [],
                "profile": {"framework": "node-test", "target_module": "../../src/target.mjs", "output_file": "tests/generated/target.test.mjs"},
                "cases": [{"id": "UT-1", "requirement_ids": ["REQ-1"], "title": "去除首尾空格", "arrange": ["const input = ' value ';"], "act": "const actual = target.normalize(input);", "assert": ["assert.equal(actual, 'value');"]}],
            }
            request_path = repo / "request.json"
            request_path.write_text(json.dumps(request), encoding="utf-8")
            args = argparse.Namespace(type="unit", request=str(request_path), repo_root=str(repo), profile=None, report=None, force=False)
            self.assertEqual(MODULE.generate(args), 0)
            generated = repo / "tests" / "generated" / "target.test.mjs"
            self.assertIn("assert.equal(actual, 'value');", generated.read_text(encoding="utf-8"))
            report = json.loads(generated.with_suffix(generated.suffix + ".generation.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["generated"], 1)
            self.assertEqual(report["sources"][0]["requirement_ids"], ["REQ-1"])

    def test_all_types_are_registered(self):
        self.assertEqual(set(MODULE.GENERATION_TYPES), {"unit", "contract", "integration", "e2e", "resilience"})

    def test_contract_generates_status_and_field_assertions(self):
        generator = MODULE.generator_for("contract")
        request = {"profile": {"framework": "node-test-fetch", "output_file": "tests/api.test.mjs", "base_url": "http://localhost:8080"}, "cases": [{"id": "CT-1", "requirement_ids": ["REQ-1"], "method": "GET", "path": "/api/items", "expected_status": 200, "response_json": True, "assertions": ["assert.equal(actual.items.length, 0);"]}]}
        generator.validate(request)
        source, cases = generator.render(request)
        self.assertIn("assert.equal(response.status, 200);", source)
        self.assertIn("assert.equal(actual.items.length, 0);", source)

    def test_contract_renders_actual_assertions_even_without_response_json_flag(self):
        generator = MODULE.generator_for("contract")
        request = {"profile": {"framework": "node-test-fetch", "output_file": "tests/api.test.mjs", "base_url": "http://localhost:8080"}, "cases": [{"id": "CT-1", "requirement_ids": ["REQ-1"], "method": "GET", "path": "/api/items/1", "expected_status": 200, "assertions": ["assert.equal(actual.name, 'demo');"]}]}
        source, cases = generator.render(request)
        self.assertEqual(cases[0]["status"], "generated")
        self.assertIn("const actual = await response.json();", source)
        self.assertIn("assert.equal(actual.name, 'demo');", source)
        self.assertEqual(cases[0]["status"], "generated")

    def test_contract_renders_authenticated_setup_and_headers(self):
        generator = MODULE.generator_for("contract")
        request = {"profile": {"framework": "node-test-fetch", "output_file": "tests/api.test.mjs", "base_url": "http://localhost/dev-api/"},
                   "cases": [{"id": "CT-2", "requirement_ids": ["REQ-2"], "method": "POST", "path": "prop/order",
                              "expected_status": 200, "response_json": True, "request_body": {"quantity": 1.5},
                              "request_setup": ["const token = 'test-token';"],
                              "request_headers": ["'Authorization': `Bearer ${token}`"],
                              "assertions": ["assert.equal(actual.code, 409);"]}]}
        generator.validate(request)
        source, _ = generator.render(request)
        self.assertIn("const token = 'test-token';", source)
        self.assertIn("'Authorization': `Bearer ${token}`", source)

    def test_contract_renders_approved_dynamic_request_body(self):
        generator = MODULE.generator_for("contract")
        request = {"profile": {"framework": "node-test-fetch", "output_file": "tests/api.test.mjs", "base_url": "http://localhost/dev-api/"},
                   "cases": [{"id": "CT-3", "requirement_ids": ["REQ-3"], "method": "POST", "path": "prop/order",
                              "expected_status": 200, "request_body_code": "buildPayload()",
                              "request_setup": ["const payload = buildPayload();"],
                              "assertions": ["assert.equal(actual.code, 200);"]}]}
        generator.validate(request)
        source, cases = generator.render(request)
        self.assertEqual(cases[0]["status"], "generated")
        self.assertIn("body: JSON.stringify(buildPayload()),", source)
        self.assertNotIn('"request_body_code"', source)

    def test_integration_missing_behavior_is_disabled(self):
        generator = MODULE.generator_for("integration")
        request = {"profile": {"framework": "java-spring-junit5", "output_file": "src/test/java/ExampleTest.java", "package": "example", "test_class": "ExampleTest"}, "cases": [{"id": "IT-1", "requirement_ids": ["REQ-1"]}]}
        generator.validate(request)
        source, cases = generator.render(request)
        self.assertIn("@Disabled", source)
        self.assertEqual(cases[0]["status"], "scaffolded-disabled")

    def test_e2e_generates_confirmed_playwright_steps(self):
        generator = MODULE.generator_for("e2e")
        request = {"profile": {"framework": "playwright-test", "output_file": "tests/e2e/example.spec.ts", "base_url": "http://localhost", "helper_import": "./helpers.mjs", "helper_namespace": "h"}, "cases": [{"id": "E2E-1", "requirement_ids": ["REQ-1"], "setup": ["const h = await import('./helpers.mjs');", "await page.goto('/');"], "steps": ["await page.getByRole('button', { name: 'Save' }).click();"], "assertions": ["await expect(page.getByText('Saved')).toBeVisible();"]}]}
        generator.validate(request)
        source, cases = generator.render(request)
        self.assertIn("import { test, expect } from '@playwright/test';", source)
        self.assertIn("import assert from 'node:assert/strict';", source)
        self.assertIn('import * as h from "./helpers.mjs";', source)
        self.assertIn("await page.goto(baseUrl, { waitUntil: 'domcontentloaded' });", source)
        self.assertNotIn("const h = await import('./helpers.mjs');", source)
        self.assertIn("getByRole('button'", source)
        self.assertEqual(cases[0]["status"], "generated")

    def test_resilience_requires_non_production_isolation_and_cleanup(self):
        generator = MODULE.generator_for("resilience")
        request = {"profile": {"framework": "node-test", "output_file": "tests/resilience/retry.test.mjs", "safety": {"environment": "local-test", "production": False, "data_isolated": True, "cleanup": ["await removeTestData();"]}}, "cases": [{"id": "R-1", "requirement_ids": ["REQ-1"], "arrange": ["const id = await createTestData();"], "act": ["await submitTwice(id);"], "assert": ["assert.equal(await countById(id), 1);"]}]}
        generator.validate(request)
        source, cases = generator.render(request)
        self.assertIn("finally", source)
        self.assertIn("await removeTestData();", source)
        self.assertEqual(cases[0]["status"], "generated")

    def test_resilience_rejects_production_profile(self):
        generator = MODULE.generator_for("resilience")
        request = {"profile": {"framework": "node-test", "output_file": "x.mjs", "safety": {"environment": "production", "production": True, "data_isolated": True, "cleanup": "await cleanup();"}}, "cases": [{"id": "R-1", "requirement_ids": ["REQ-1"]}]}
        with self.assertRaisesRegex(ValueError, "生产环境"):
            generator.validate(request)

    def test_placeholder_comments_do_not_enable_any_test_type(self):
        scenarios = [
            ("contract", {"profile": {"framework": "node-test-fetch", "output_file": "x.mjs", "base_url": "http://localhost"}, "cases": [{"id": "C-1", "requirement_ids": ["R-1"], "method": "GET", "path": "/", "expected_status": 200, "assertions": ["// TODO: 填写契约断言"]}]}),
            ("integration", {"profile": {"framework": "java-spring-junit5", "output_file": "x.java", "package": "example", "test_class": "ExampleTest"}, "cases": [{"id": "I-1", "requirement_ids": ["R-1"], "arrange": ["// TODO"], "act": "// TODO", "assert": ["// TODO"]}]}),
            ("e2e", {"profile": {"framework": "playwright-test", "output_file": "x.spec.ts", "base_url": "http://localhost"}, "cases": [{"id": "E-1", "requirement_ids": ["R-1"], "setup": ["// TODO"], "steps": ["// TODO"], "assertions": ["// TODO"]}]}),
            ("resilience", {"profile": {"framework": "node-test", "output_file": "x.mjs", "safety": {"environment": "local-test", "production": False, "data_isolated": True, "cleanup": ["// TODO"]}}, "cases": [{"id": "R-1", "requirement_ids": ["R-1"], "arrange": ["// TODO"], "act": ["// TODO"], "assert": ["// TODO"]}]}),
        ]
        for generation_type, request in scenarios:
            with self.subTest(generation_type=generation_type):
                generator = MODULE.generator_for(generation_type)
                generator.validate(request)
                _, cases = generator.render(request)
                self.assertEqual(cases[0]["status"], "scaffolded-disabled")


if __name__ == "__main__":
    unittest.main()
