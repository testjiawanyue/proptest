# -*- coding: utf-8 -*-
"""阶段4独立评审与本地CodeQL适配器测试。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

QUALITYFLOW_ROOT = Path(__file__).resolve().parents[1]
if str(QUALITYFLOW_ROOT) not in sys.path:
    sys.path.insert(0, str(QUALITYFLOW_ROOT))

from adapters.f2_pr_selfcheck.common import write_json
from adapters.f3_independent_review.codeql_runner import parse_sarif, run_codeql
from adapters.f3_independent_review.review_writer import (
    make_review_check,
    validate_prior_evidence,
    validate_review_checklist,
    validate_review_decision,
    write_stage4_result,
)


class Stage4AdapterTest(unittest.TestCase):
    """覆盖CodeQL、独立评审检查单和G3裁定契约。"""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.repo = self.root / "repo"
        self.run_dir = self.root / "run"
        self.stage_dir = self.run_dir / "stages" / "f3-independent-review"
        self.raw_dir = self.stage_dir / "raw" / "attempt-001"
        self.repo.mkdir(parents=True)
        self.raw_dir.mkdir(parents=True)
        self.manifest = {
            "run_id": "RUN-001",
            "change_id": "CHANGE-001",
            "module": "order-management",
            "commit": "head123",
            "base_commit": "base123",
            "working_tree": {"status": "clean", "diff_hash": "clean-hash"},
            "environment": {"fingerprint": "env-001"},
            "owners": {"author": "实现作者", "reviewer": "独立评审人"},
            "stages": [],
        }

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_sarif_normalization_and_security_severity(self) -> None:
        """SARIF规则、位置和security-severity应归一到统一发现。"""
        sarif = {
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {"driver": {"name": "CodeQL", "semanticVersion": "2.20.0", "rules": [
                        {
                            "id": "java/sql-injection",
                            "defaultConfiguration": {"level": "error"},
                            "properties": {"security-severity": "9.8"},
                        }
                    ]}},
                    "results": [
                        {
                            "ruleId": "java/sql-injection",
                            "message": {"text": "SQL注入风险"},
                            "locations": [{"physicalLocation": {
                                "artifactLocation": {"uri": "ruoyi-prop/src/main/java/com/ruoyi/prop/order/OrderMapper.java"},
                                "region": {"startLine": 88},
                            }}],
                        }
                    ],
                }
            ],
        }
        findings = parse_sarif(
            sarif,
            repo_root=self.repo,
            base_sha="base123",
            head_sha="head123",
            worktree_fingerprint_value="fp-001",
        )
        self.assertEqual(1, len(findings))
        self.assertEqual("critical", findings[0]["severity"])
        self.assertEqual("ruoyi-prop/src/main/java/com/ruoyi/prop/order/OrderMapper.java", findings[0]["file"])
        self.assertEqual("head123", findings[0]["head_sha"])

    def test_codeql_license_not_confirmed_is_not_run(self) -> None:
        """私有仓库许可未确认时，CodeQL不得执行或伪造通过。"""
        profile = self._codeql_profile(license_confirmed=False)
        with mock.patch("adapters.f3_independent_review.codeql_runner.current_commit", return_value="head123"), mock.patch(
            "adapters.f3_independent_review.codeql_runner.worktree_fingerprint",
            return_value={"status": "clean", "fingerprint": "fp-clean"},
        ):
            result = run_codeql(
                profile=profile,
                manifest=self.manifest,
                repo_root=self.repo,
                raw_dir=self.raw_dir,
                run_dir=self.run_dir,
                env={},
            )
        self.assertEqual("not_run", result["status"])
        self.assertFalse(result["metadata"]["usable_as_current_evidence"])
        self.assertEqual("codeql_license_not_confirmed", result["metadata"]["reason"])

    def test_codeql_confirmed_license_without_evidence_is_error(self) -> None:
        """许可标记为已确认但缺少确认人、范围和证据时必须阻断。"""
        profile = self._codeql_profile(license_confirmed=True, query_pack_version="1.12.2")
        profile["codeql"]["license_evidence"] = None
        with mock.patch("adapters.f3_independent_review.codeql_runner.current_commit", return_value="head123"), mock.patch(
            "adapters.f3_independent_review.codeql_runner.worktree_fingerprint",
            return_value={"status": "clean", "fingerprint": "fp-clean"},
        ):
            result = run_codeql(
                profile=profile,
                manifest=self.manifest,
                repo_root=self.repo,
                raw_dir=self.raw_dir,
                run_dir=self.run_dir,
                env={},
            )
        self.assertEqual("error", result["status"])
        self.assertFalse(result["metadata"]["usable_as_current_evidence"])
        self.assertEqual("codeql_license_evidence_incomplete", result["metadata"]["reason"])

    def test_codeql_query_suite_must_use_pinned_version(self) -> None:
        """查询包版本已锁定时，查询集必须使用同一固定版本。"""
        profile = self._codeql_profile(license_confirmed=True, query_pack_version="1.12.2")
        profile["codeql"]["query_suite"] = "codeql/java-queries:codeql-suites/java-code-scanning.qls"
        with mock.patch("adapters.f3_independent_review.codeql_runner.current_commit", return_value="head123"), mock.patch(
            "adapters.f3_independent_review.codeql_runner.worktree_fingerprint",
            return_value={"status": "clean", "fingerprint": "fp-clean"},
        ):
            result = run_codeql(
                profile=profile,
                manifest=self.manifest,
                repo_root=self.repo,
                raw_dir=self.raw_dir,
                run_dir=self.run_dir,
                env={},
            )
        self.assertEqual("error", result["status"])
        self.assertEqual("codeql_query_suite_version_mismatch", result["metadata"]["reason"])
        self.assertFalse(result["metadata"]["usable_as_current_evidence"])

    def test_codeql_dirty_worktree_blocks_formal_evidence(self) -> None:
        """工作树不干净时正式CodeQL检查只能阻断，不能作为G3证据。"""
        profile = self._codeql_profile(license_confirmed=True, query_pack_version="2.20.0")
        with mock.patch("adapters.f3_independent_review.codeql_runner.current_commit", return_value="head123"), mock.patch(
            "adapters.f3_independent_review.codeql_runner.worktree_fingerprint",
            return_value={"status": "dirty", "fingerprint": "fp-dirty"},
        ):
            result = run_codeql(
                profile=profile,
                manifest=self.manifest,
                repo_root=self.repo,
                raw_dir=self.raw_dir,
                run_dir=self.run_dir,
                env={},
                preview=False,
            )
        self.assertEqual("unconfirmed", result["status"])
        self.assertFalse(result["metadata"]["usable_as_current_evidence"])
        self.assertEqual("worktree_dirty", result["metadata"]["reason"])

    def test_review_checklist_requires_independence_and_complete_items(self) -> None:
        """检查单必须独立且覆盖全部必填评审项。"""
        review_file = self.root / "checklist.json"
        required_ids = ["REV-001", "REV-003", "REV-004", "REV-005", "REV-006", "REV-008"]
        write_json(
            review_file,
            {
                "schema_version": "1.0",
                "reviewer": "实现作者",
                "author": "实现作者",
                "reviewed_at": "2026-11-25T10:00:00+08:00",
                "independent": False,
                "checklist": [
                    {"id": item_id, "result": "passed", "note": "已核验"}
                    for item_id in required_ids
                ],
                "findings": [],
            },
        )
        result = validate_review_checklist(
            review_file=review_file,
            required_ids=required_ids,
            reviewer="实现作者",
            author="实现作者",
            allow_not_applicable=False,
            stage_dir=self.stage_dir,
            run_dir=self.run_dir,
        )
        self.assertEqual("failed", result["status"])
        self.assertIn("独立", result["message"])

    def test_conditional_decision_requires_exception_and_expiry(self) -> None:
        """条件通过裁定必须包含例外编号和到期时间。"""
        decision_file = self.root / "decision.json"
        write_json(
            decision_file,
            {
                "schema_version": "1.0",
                "reviewer": "独立评审人",
                "decided_at": "2026-11-25T11:00:00+08:00",
                "decision": "conditional",
                "merge_recommendation": "条件允许",
                "rationale": "低风险问题限期修复",
                "approver": "质量负责人",
                "conditions": ["修复后合入"],
                "exception_id": None,
                "expires_at": None,
                "residual_risks": ["存在低风险样式问题"],
            },
        )
        result = validate_review_decision(
            decision_file=decision_file,
            reviewer="独立评审人",
            stage_dir=self.stage_dir,
            run_dir=self.run_dir,
        )
        self.assertEqual("failed", result["status"])
        self.assertIn("exception_id", result["message"])
        self.assertTrue((self.stage_dir / "review-decision.md").exists())

    def test_stage4_writer_blocks_required_check_failure(self) -> None:
        """必需检查未通过时，G3必须阻断并落盘全部核心产物。"""
        gate = {"checks": [{"id": "REV-009", "required": True, "severity": "blocking", "source": "automated"}]}
        check = make_review_check("REV-009", "error", "CodeQL未安装", [])
        codeql = {"status": "error", "message": "CodeQL未安装", "findings": [], "metadata": {"usable_as_current_evidence": False}}
        decision = {
            "status": "passed",
            "message": "裁定完整",
            "payload": {
                "reviewer": "独立评审人",
                "approver": "质量负责人",
                "decided_at": "2026-11-25T11:00:00+08:00",
                "decision": "allow",
                "rationale": "允许",
                "merge_recommendation": "允许",
                "conditions": [],
                "exception_id": None,
                "expires_at": None,
            },
            "requested_outcome": "pass",
            "evidence": [],
        }
        result = write_stage4_result(
            run_dir=self.run_dir,
            stage_dir=self.stage_dir,
            manifest=self.manifest,
            gate=gate,
            checks=[check],
            findings=[],
            codeql=codeql,
            checklist={"status": "passed"},
            decision=decision,
            notes={"reviewer": "独立评审人", "author": "实现作者"},
        )
        self.assertEqual("block", result["outcome"])
        for name in ("result.json", "result.md", "review-report.md", "findings.json", "codeql-findings.json"):
            self.assertTrue((self.stage_dir / name).exists(), name)

    def test_prior_evidence_rejects_commit_mismatch(self) -> None:
        """F0-F2结果未绑定当前提交时必须失败。"""
        for index, flow_id in enumerate(("F0", "F1", "F2"), start=1):
            stage_dir = self.run_dir / "stages" / flow_id.lower()
            stage_dir.mkdir(parents=True, exist_ok=True)
            result_path = stage_dir / "result.json"
            write_json(result_path, {"outcome": "pass", "commit": f"old-{index}", "evidence": []})
            self.manifest["stages"].append({"flow_id": flow_id, "result_path": result_path.relative_to(self.run_dir).as_posix()})
        f2_dir = self.run_dir / "stages" / "f2"
        write_json(f2_dir / "gate-results.json", {"notes": {"requirementIds": ["FEAT-10"]}})
        result = validate_prior_evidence(run_dir=self.run_dir, manifest=self.manifest)
        self.assertEqual("failed", result["status"])
        self.assertIn("未绑定当前提交", result["message"])

    def _codeql_profile(self, *, license_confirmed: bool, query_pack_version: str = "待确认") -> dict:
        """构造最小CodeQL测试配置。"""
        return {
            "codeql": {
                "enabled": True,
                "license_confirmed": license_confirmed,
                "license_status": "confirmed" if license_confirmed else "unconfirmed",
                "license_confirmed_by": "测试确认人" if license_confirmed else None,
                "license_confirmed_at": "2026-11-25T10:00:00+08:00" if license_confirmed else None,
                "license_product": "GitHub Advanced Security" if license_confirmed else None,
                "license_scope": "CNB私有仓库测试范围" if license_confirmed else None,
                "license_basis": "测试授权记录" if license_confirmed else None,
                "license_valid_until": "2027-11-25" if license_confirmed else None,
                "license_evidence": "测试授权证据" if license_confirmed else None,
                "executable": "codeql",
                "language": "java",
                "source_root": str(self.repo),
                "query_suite": (
                    f"codeql/java-queries@{query_pack_version}:codeql-suites/java-code-scanning.qls"
                    if not query_pack_version.startswith("待")
                    else "codeql/java-queries:codeql-suites/java-code-scanning.qls"
                ),
                "query_pack_version": query_pack_version,
                "require_query_pack_version": True,
                "blocking_severities": ["critical", "high"],
                "database_name": "codeql-db-java",
                "sarif_file": "codeql-java.sarif",
                "build": {"executable": "mvn", "args": [], "cwd": "{repo_root}"},
            }
        }


if __name__ == "__main__":
    unittest.main(verbosity=2)
