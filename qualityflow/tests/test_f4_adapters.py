# -*- coding: utf-8 -*-
"""F4 分层验证、Oracle、缺陷和人工准出适配器测试。"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

QUALITYFLOW_ROOT = Path(__file__).resolve().parents[1]
if str(QUALITYFLOW_ROOT) not in sys.path:
    sys.path.insert(0, str(QUALITYFLOW_ROOT))

from adapters.f2_pr_selfcheck.common import now_iso, read_yaml, sha256_file, write_json, write_text
from adapters.f4_layered_verification.defect_classifier import evaluate_defects
from adapters.f4_layered_verification.environment_adapter import validate_account_matrix, validate_environment_snapshot
from adapters.f4_layered_verification.layer_evaluator import evaluate_layers
from adapters.f4_layered_verification.manual_acceptance import evaluate_manual_acceptance
from adapters.f4_layered_verification.oracle_evaluator import evaluate_oracles
from adapters.f4_layered_verification.preflight import run_preflight
from adapters.f4_layered_verification.result_writer import validate_f4_artifacts, write_f4_result
from adapters.f4_layered_verification.runner import run_f4


ROLES = [
    "order-admin",
    "no-permission",
]
ORACLE_IDS = ["ORD-STATE-01", "ORD-DATA-01", "ORD-FILE-01", "ORD-AUTH-01"]


class F4AdapterTest(unittest.TestCase):
    """覆盖 F4 的关键失败关闭和通过路径。"""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.run_dir = self.root / "run"
        self.stage_dir = self.run_dir / "stages" / "f4-layered-verification"
        self.run_dir.mkdir(parents=True)
        self.stage_dir.mkdir(parents=True)
        self.repo = self.root / "repo"
        self._make_git_repo()
        self.commit = subprocess.check_output(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"], text=True, encoding="utf-8"
        ).strip()
        self.manifest = {
            "schema_version": "1.0",
            "run_id": "RUN-F4-001",
            "change_id": "CHG-F4-001",
            "module": "order-management",
            "risk_level": "P0",
            "commit": self.commit,
            "working_tree": {"status": "clean", "diff_hash": "clean"},
            "environment": {"name": "test", "fingerprint": "env-f4-001"},
            "owners": {"author": "实现作者", "reviewer": "独立评审人", "approver": "质量审批人"},
            "stages": [],
        }
        self.gate = read_yaml(QUALITYFLOW_ROOT / "config" / "gates" / "f4-layered-verification.yaml")
        self.profile = self._profile()
        self.test_manifest = self._test_manifest()
        self.environment = self._environment()
        self.accounts = self._accounts()

    def tearDown(self) -> None:
        self._temp.cleanup()

    def _make_git_repo(self) -> None:
        self.repo.mkdir(parents=True)
        subprocess.run(["git", "init"], cwd=self.repo, check=True, capture_output=True)
        (self.repo / "README.md").write_text("f4 fixture\n", encoding="utf-8")
        subprocess.run(["git", "config", "user.email", "f4@example.test"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "F4 Test"], cwd=self.repo, check=True)
        subprocess.run(["git", "add", "README.md"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-m", "fixture"], cwd=self.repo, check=True, capture_output=True)

    def _ensure_evidence(self, relative_path: str) -> str:
        """创建测试用运行内证据文件并返回相对路径。"""
        target = self.run_dir / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"fixture:{relative_path}\n", encoding="utf-8")
        return relative_path

    def _evidence_object(self, evidence_type: str) -> dict:
        path = self._ensure_evidence(f"evidence/{evidence_type}.json")
        return {
            "type": evidence_type,
            "path": path,
            "sha256": sha256_file(self.run_dir / path),
            "redacted": False,
            "description": "test fixture",
        }

    def _profile(self) -> dict:
        return {
            "version": 1,
            "id": "order-f4-test",
            "module": "order-management",
            "mode_default": "evidence-check",
            "repository": {"path": str(self.repo)},
            "risk_layers": {
                "P0": ["L0", "L1", "L2", "L3", "L4", "L5"],
                "P1": ["L0", "L1", "L2", "L3", "L4"],
                "P2": ["L0", "L1", "L4-lite"],
                "P3": ["L0-lite"],
            },
            "source_checks": {
                "VER-003": "ui",
                "VER-004": "api",
                "VER-005": "db",
                "VER-006": "file",
                "VER-007": "permission",
                "VER-008": "concurrency",
            },
            "environment": {"required_services": ["backend", "frontend", "mysql"], "freshness_hours": 24},
            "accounts": {"required_roles": ROLES},
            "preflight": {"required_f1_artifacts": [], "template_integrity": {"required": False}},
            "oracle_policy": {"required_ids": ORACLE_IDS, "optional_ids": []},
            "defect_policy": {},
            "manual_acceptance": {
                "physical_print": True,
                "required_fields": ["printer_or_device", "operator", "checked_at", "document_version", "result", "evidence_path"],
            },
            "outputs": {},
        }

    def _test_manifest(self) -> dict:
        cases = [
            {"case_id": "C-L0", "title": "构建", "layer": "L0", "runner": "qualityflow-artifact", "required_evidence": ["file"], "enabled": True},
            {"case_id": "C-L1", "title": "单元", "layer": "L1", "runner": "maven-junit", "required_evidence": ["junit"], "enabled": True},
            {"case_id": "C-L2", "title": "契约", "layer": "L2", "runner": "api-contract", "required_evidence": ["api", "db"], "enabled": True},
            {"case_id": "C-L3", "title": "回归", "layer": "L3", "runner": "tsx-runtime", "required_evidence": ["ui", "api", "db"], "enabled": True},
            {"case_id": "C-L4", "title": "业务", "layer": "L4", "runner": "tsx-runtime", "required_evidence": ["ui", "api", "db", "file", "permission"], "enabled": True},
            {"case_id": "C-L5", "title": "韧性", "layer": "L5", "runner": "tsx-runtime", "required_evidence": ["api", "db", "concurrency"], "enabled": True},
            {"case_id": "C-L0-LITE", "title": "轻量构建", "layer": "L0-lite", "runner": "qualityflow-artifact", "required_evidence": ["file"], "enabled": True},
            {"case_id": "C-L4-LITE", "title": "轻量业务", "layer": "L4-lite", "runner": "manual", "required_evidence": ["ui", "api", "permission"], "enabled": True},
        ]
        return {"version": "1.0", "id": "manifest", "module": "order-management", "cases": cases}

    def _environment(self) -> dict:
        return {
            "version": "1.0",
            "current": True,
            "run_id": self.manifest["run_id"],
            "change_id": self.manifest["change_id"],
            "commit": self.commit,
            "fingerprint": "env-f4-001",
            "captured_at": now_iso(),
            "production": False,
            "services": {
                "backend": {"status": "passed", "evidence_path": self._ensure_evidence("evidence/backend.json")},
                "frontend": {"status": "passed", "evidence_path": self._ensure_evidence("evidence/frontend.json")},
                "mysql": {"status": "passed", "evidence_path": self._ensure_evidence("evidence/mysql.json")},
            },
            "database": {
                "read_only": True,
                "dsn_ref": "env://QF_ORDER_DB_READONLY_DSN",
                "probe": {"status": "passed", "evidence_path": self._ensure_evidence("evidence/db-probe.json")},
            },
            "data": {"seed_version": "seed-v1", "isolated": True, "isolation_id": "iso-1", "cleanup_plan": "cleanup.md"},
        }

    def _accounts(self) -> dict:
        return {
            "version": "1.0",
            "current": True,
            "account_matrix_version": "accounts-v1",
            "run_id": self.manifest["run_id"],
            "change_id": self.manifest["change_id"],
            "commit": self.commit,
            "environment_fingerprint": "env-f4-001",
            "users": [
                {"role": role, "available": True, "credential_ref": f"env://QF_{role.upper().replace('-', '_')}"}
                for role in ROLES
            ],
        }

    def _layers(self, *, current: bool = True) -> dict:
        evidence_by_case = {
            "C-L0": ["file"],
            "C-L1": ["junit"],
            "C-L2": ["api", "db"],
            "C-L3": ["ui", "api", "db"],
            "C-L4": ["ui", "api", "db", "file", "permission"],
            "C-L5": ["api", "db", "concurrency"],
        }
        return {
            "version": "1.0",
            "current_evidence": current,
            "historical_evidence_used": not current,
            "run_id": self.manifest["run_id"],
            "change_id": self.manifest["change_id"],
            "commit": self.commit,
            "environment_fingerprint": "env-f4-001",
            "layers": [{"layer": layer, "status": "passed", "message": "通过"} for layer in ["L0", "L1", "L2", "L3", "L4", "L5"]],
            "case_results": [
                {"case_id": case_id, "status": "passed", "message": "通过", "evidence": [self._evidence_object(item) for item in evidence]}
                for case_id, evidence in evidence_by_case.items()
            ],
        }

    def _oracle_source(self) -> dict:
        evidence = {
            "ORD-STATE-01": ["ui", "api", "db"],
            "ORD-DATA-01": ["ui", "api", "db"],
            "ORD-FILE-01": ["ui", "api", "db", "file"],
            "ORD-AUTH-01": ["ui", "api", "permission"],
        }
        return {
            "version": "1.0",
            "oracles": [
                {"id": oracle_id, "name": oracle_id, "priority": "P0", "requiredAssertions": ["A1", "A2"], "evidence": evidence[oracle_id]}
                for oracle_id in ORACLE_IDS
            ],
        }

    def _oracle_results(self, *, fail_first: bool = False, assertion_count: int = 2, current: bool = True) -> dict:
        self._ensure_evidence("evidence/api.json")
        evidence = {
            "ORD-STATE-01": ["ui", "api", "db"],
            "ORD-DATA-01": ["ui", "api", "db"],
            "ORD-FILE-01": ["ui", "api", "db", "file"],
            "ORD-AUTH-01": ["ui", "api", "permission"],
        }
        results = []
        for oracle_id in ORACLE_IDS:
            assertions = []
            for index in range(assertion_count):
                status = "failed" if fail_first and oracle_id == "ORD-STATE-01" and index == 0 else "passed"
                assertions.append({"assertion_id": f"{oracle_id}-A{index + 1}", "source": "api", "status": status, "evidence_ref": "evidence/api.json"})
            results.append(
                {
                    "oracle_id": oracle_id,
                    "status": "passed",
                    "current_evidence": current,
                    "assertions": assertions,
                    "evidence": [self._evidence_object(item) for item in evidence[oracle_id]],
                }
            )
        return {
            "version": "1.0",
            "current_evidence": current,
            "run_id": self.manifest["run_id"],
            "change_id": self.manifest["change_id"],
            "commit": self.commit,
            "environment_fingerprint": "env-f4-001",
            "oracle_results": results,
        }

    def _manual(self, *, decision: str = "pass", signed: bool = True) -> dict:
        if signed:
            self._ensure_evidence("evidence/manual/business.pdf")
            self._ensure_evidence("evidence/manual/quality.pdf")
            self._ensure_evidence("evidence/manual/print.jpg")
        return {
            "version": "1.0",
            "current_evidence": True,
            "run_id": self.manifest["run_id"],
            "change_id": self.manifest["change_id"],
            "commit": self.commit,
            "environment_fingerprint": "env-f4-001",
            "decision": decision,
            "business_acceptance": {
                "accepted_by": "业务验收人" if signed else None,
                "role": "业务负责人",
                "accepted_at": now_iso() if signed else None,
                "signature_ref": "sig://business" if signed else None,
                "evidence_path": "evidence/manual/business.pdf" if signed else None,
            },
            "quality_approval": {
                "approved_by": "质量审批人" if signed else None,
                "role": "质量负责人",
                "approved_at": now_iso() if signed else None,
                "signature_ref": "sig://quality" if signed else None,
                "evidence_path": "evidence/manual/quality.pdf" if signed else None,
            },
            "physical_print": {
                "required": True,
                "completed": signed,
                "printer_or_device": "PRINTER-01" if signed else None,
                "operator": "打印验收人" if signed else None,
                "checked_at": now_iso() if signed else None,
                "document_version": "delivery-note-v3" if signed else None,
                "result": "passed" if signed else None,
                "evidence_path": "evidence/manual/print.jpg" if signed else None,
            },
            "exception_id": None,
            "expires_at": None,
            "rationale": "业务验收通过" if decision == "pass" else None,
            "residual_risks": [],
        }

    def test_upstream_g3_missing_blocks_f4(self) -> None:
        preflight = run_preflight(
            run_dir=self.run_dir,
            manifest=self.manifest,
            profile=self.profile,
            profile_path=self.root / "profile.yaml",
            environment_document=self.environment,
            account_document=self.accounts,
            repo_root=self.repo,
        )
        upstream = next(item for item in preflight["checks"] if item["id"] == "UPSTREAM-G3")
        self.assertEqual("not_run", upstream["status"])
        self.assertNotEqual("passed", preflight["status"])

    def test_production_and_fingerprint_mismatch_block(self) -> None:
        production = self._environment()
        production["production"] = True
        result = validate_environment_snapshot(production, manifest=self.manifest, profile=self.profile)
        self.assertEqual("failed", result["status"])
        mismatch = self._environment()
        mismatch["fingerprint"] = "old-env"
        result = validate_environment_snapshot(mismatch, manifest=self.manifest, profile=self.profile)
        self.assertEqual("unconfirmed", result["status"])

    def test_account_matrix_and_readonly_database_required(self) -> None:
        accounts = self._accounts()
        accounts["users"] = [item for item in accounts["users"] if item["role"] != "no-permission"]
        result = validate_account_matrix(accounts, manifest=self.manifest, profile=self.profile)
        self.assertEqual("unconfirmed", result["status"])
        accounts = self._accounts()
        accounts["environment_fingerprint"] = "old-env"
        result = validate_account_matrix(accounts, manifest=self.manifest, profile=self.profile)
        self.assertEqual("unconfirmed", result["status"])
        environment = self._environment()
        environment["database"]["read_only"] = False
        result = validate_environment_snapshot(environment, manifest=self.manifest, profile=self.profile)
        self.assertEqual("failed", result["status"])

    def test_order_profile_uses_only_admin_and_no_permission_accounts(self) -> None:
        profile = read_yaml(QUALITYFLOW_ROOT / "config" / "profiles" / "order-f4-layered-verification.yaml")
        self.assertEqual(["order-admin", "no-permission"], profile["accounts"]["required_roles"])
        template = (QUALITYFLOW_ROOT / "templates" / "f4" / "account-matrix.json").read_text(encoding="utf-8")
        self.assertNotIn('"password"', template)

    def test_oracle_missing_assertion_is_unconfirmed(self) -> None:
        result = evaluate_oracles(
            source_document=self._oracle_source(),
            results_document=self._oracle_results(assertion_count=1),
            required_ids=ORACLE_IDS,
            optional_ids=[],
            manifest=self.manifest,
        )
        self.assertEqual("unconfirmed", result["checks"]["ORD-STATE-01"]["status"])

    def test_oracle_failed_assertion_is_failed(self) -> None:
        result = evaluate_oracles(
            source_document=self._oracle_source(),
            results_document=self._oracle_results(fail_first=True),
            required_ids=ORACLE_IDS,
            optional_ids=[],
            manifest=self.manifest,
        )
        self.assertEqual("failed", result["checks"]["ORD-STATE-01"]["status"])

    def test_oracle_wrong_assertion_id_is_unconfirmed(self) -> None:
        results = self._oracle_results()
        results["oracle_results"][0]["assertions"][0]["assertion_id"] = "WRONG-ID"
        result = evaluate_oracles(
            source_document=self._oracle_source(),
            results_document=results,
            required_ids=ORACLE_IDS,
            optional_ids=[],
            manifest=self.manifest,
        )
        self.assertEqual("unconfirmed", result["checks"]["ORD-STATE-01"]["status"])

    def test_layer_file_evidence_requires_sha256(self) -> None:
        layers = self._layers()
        layers["case_results"][0]["evidence"][0]["sha256"] = None
        result = evaluate_layers(
            layers,
            manifest=self.manifest,
            test_manifest=self.test_manifest,
            profile=self.profile,
            run_dir=self.run_dir,
        )
        self.assertNotEqual("passed", result["status"])
        self.assertIn("sha256", result["message"])

    def test_layer_evidence_directory_is_rejected(self) -> None:
        layers = self._layers()
        directory = self.run_dir / "evidence" / "directory"
        directory.mkdir(parents=True, exist_ok=True)
        layers["case_results"][0]["evidence"] = [
            {"type": "file", "path": "evidence/directory", "sha256": None}
        ]
        result = evaluate_layers(
            layers,
            manifest=self.manifest,
            test_manifest=self.test_manifest,
            profile=self.profile,
            run_dir=self.run_dir,
        )
        self.assertNotEqual("passed", result["status"])
        self.assertIn("必须是文件", result["message"])

    def test_p1_concurrency_source_is_not_applicable(self) -> None:
        self.manifest["risk_level"] = "P1"
        layers = self._layers()
        result = evaluate_layers(
            layers,
            manifest=self.manifest,
            test_manifest=self.test_manifest,
            profile=self.profile,
            run_dir=self.run_dir,
        )
        self.assertEqual("passed", result["status"])
        self.assertFalse(result["source_results"]["VER-008"]["applicable"])

    def test_historical_layers_are_not_current_evidence(self) -> None:
        result = evaluate_layers(self._layers(current=False), manifest=self.manifest, test_manifest=self.test_manifest, profile=self.profile)
        self.assertNotEqual("passed", result["status"])
        self.assertIn("current_evidence", result["message"])

    def test_open_high_defect_blocks(self) -> None:
        document = {"version": "1.0", "defects": [{"id": "D-1", "severity": "P0", "classification": "real-defect", "status": "open"}]}
        result = evaluate_defects(document)
        self.assertEqual("failed", result["status"])

    def test_manual_signature_missing_blocks(self) -> None:
        result = evaluate_manual_acceptance(self._manual(signed=False), manifest=self.manifest, profile=self.profile)
        self.assertEqual("unconfirmed", result["status"])

    def test_manual_unhashable_field_value_fails_closed(self) -> None:
        document = self._manual()
        document["business_acceptance"]["accepted_by"] = ["不应作为签字人"]
        result = evaluate_manual_acceptance(document, manifest=self.manifest, profile=self.profile)
        self.assertEqual("unconfirmed", result["status"])
        self.assertIn("业务验收签字缺失字段", result["message"])

    def test_expired_conditional_acceptance_blocks(self) -> None:
        document = self._manual(decision="conditional_pass")
        document["exception_id"] = "EX-001"
        document["expires_at"] = "2000-01-01T00:00:00+08:00"
        document["rationale"] = "受控例外"
        document["residual_risks"] = [
            {
                "id": "R-1",
                "risk": "模板格式风险",
                "compensating_control": "人工核对",
                "owner": "质量负责人",
                "expires_at": "2000-01-01T00:00:00+08:00",
                "approved_by": "质量审批人",
            }
        ]
        result = evaluate_manual_acceptance(document, manifest=self.manifest, profile=self.profile)
        self.assertEqual("unconfirmed", result["status"])
        self.assertIn("已过期", result["message"])

    def test_expired_accepted_risk_defect_blocks(self) -> None:
        document = {
            "version": "1.0",
            "defects": [
                {
                    "id": "D-2",
                    "severity": "P0",
                    "classification": "accepted-risk",
                    "status": "accepted-risk",
                    "approved_by": "质量审批人",
                    "expires_at": "2000-01-01T00:00:00+08:00",
                }
            ],
        }
        result = evaluate_defects(document)
        self.assertEqual("unconfirmed", result["status"])
        self.assertIn("已过期", result["message"])

    def test_writer_passes_only_with_complete_current_evidence(self) -> None:
        preflight = {"status": "passed", "message": "通过", "checks": [{"id": "UPSTREAM-G3", "status": "passed", "message": "通过"}]}
        layers = evaluate_layers(self._layers(), manifest=self.manifest, test_manifest=self.test_manifest, profile=self.profile)
        oracles = evaluate_oracles(
            source_document=self._oracle_source(),
            results_document=self._oracle_results(),
            required_ids=ORACLE_IDS,
            optional_ids=[],
            manifest=self.manifest,
        )
        defects = evaluate_defects({"version": "1.0", "defects": []})
        manual = evaluate_manual_acceptance(self._manual(), manifest=self.manifest, profile=self.profile)
        result = write_f4_result(
            run_dir=self.run_dir,
            manifest=self.manifest,
            gate=self.gate,
            profile=self.profile,
            test_manifest=self.test_manifest,
            preflight=preflight,
            layers_eval=layers,
            oracle_eval=oracles,
            defects_eval=defects,
            manual_eval=manual,
            environment_document=self.environment,
            account_document=self.accounts,
            input_provenance=[{"label": "fixture", "kind": "memory"}],
        )
        self.assertEqual("pass", result["outcome"])
        self.assertTrue(all(item["status"] == "passed" for item in result["checks"]))
        self.assertEqual([], validate_f4_artifacts(run_dir=self.run_dir, stage_dir=self.stage_dir, manifest=self.manifest, required_oracle_ids=ORACLE_IDS))
        for name in ("verification-report.md", "layers.json", "oracle-results.json", "defects.json", "raw/inputs.json"):
            self.assertTrue((self.stage_dir / name).exists(), name)

    def test_missing_artifacts_block_validation(self) -> None:
        self.stage_dir.mkdir(parents=True, exist_ok=True)
        errors = validate_f4_artifacts(run_dir=self.run_dir, stage_dir=self.stage_dir, manifest=self.manifest, required_oracle_ids=ORACLE_IDS)
        self.assertTrue(any("缺少产物" in item for item in errors))

    def test_blocked_f4_artifacts_remain_valid_without_pass_signoff(self) -> None:
        preflight = {
            "status": "not_run",
            "message": "G3 未通过",
            "checks": [{"id": "UPSTREAM-G3", "status": "not_run", "message": "G3 未通过"}],
        }
        layers = evaluate_layers(None, manifest=self.manifest, test_manifest=self.test_manifest, profile=self.profile)
        oracles = evaluate_oracles(
            source_document=self._oracle_source(),
            results_document=None,
            required_ids=ORACLE_IDS,
            optional_ids=[],
            manifest=self.manifest,
        )
        defects = evaluate_defects(None)
        manual = evaluate_manual_acceptance(None, manifest=self.manifest, profile=self.profile)
        result = write_f4_result(
            run_dir=self.run_dir,
            manifest=self.manifest,
            gate=self.gate,
            profile=self.profile,
            test_manifest=self.test_manifest,
            preflight=preflight,
            layers_eval=layers,
            oracle_eval=oracles,
            defects_eval=defects,
            manual_eval=manual,
            environment_document=None,
            account_document=None,
            input_provenance=[],
        )
        self.assertEqual("not_run", result["outcome"])
        self.assertEqual(
            [],
            validate_f4_artifacts(
                run_dir=self.run_dir,
                stage_dir=self.stage_dir,
                manifest=self.manifest,
                required_oracle_ids=ORACLE_IDS,
            ),
        )

    def test_run_f4_validate_only(self) -> None:
        config_snapshot = self.run_dir / "config-snapshot"
        config_snapshot.mkdir()
        gate_path = config_snapshot / "f4-layered-verification.yaml"
        write_text(gate_path, (QUALITYFLOW_ROOT / "config" / "gates" / "f4-layered-verification.yaml").read_text(encoding="utf-8"))
        oracle_path = self.root / "oracles.json"
        write_json(oracle_path, self._oracle_source())
        self.profile["oracle_policy"]["source"] = str(oracle_path)
        profile_path = config_snapshot / "f4-profile.yaml"
        import yaml

        profile_path.write_text(yaml.safe_dump(self.profile, allow_unicode=True, sort_keys=False), encoding="utf-8")
        write_json(config_snapshot / "f4-test-manifest.json", self.test_manifest)
        self.manifest["stages"] = [
            {
                "flow_id": "F4",
                "gate_id": "G4",
                "config_path": "config-snapshot/f4-layered-verification.yaml",
                "result_path": "stages/f4-layered-verification/result.json",
            }
        ]
        write_json(self.run_dir / "run-manifest.json", self.manifest)
        args = argparse.Namespace(
            run_dir=str(self.run_dir),
            profile=None,
            test_manifest=None,
            oracle_source=None,
            repo_root=str(self.repo),
            environment_file=None,
            account_matrix_file=None,
            layers_file=None,
            oracle_results_file=None,
            defects_file=None,
            manual_acceptance_file=None,
            preview=False,
            validate_only=True,
        )
        self.assertEqual(0, run_f4(args))


if __name__ == "__main__":
    unittest.main(verbosity=2)
