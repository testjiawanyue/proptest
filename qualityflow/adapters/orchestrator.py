# -*- coding: utf-8 -*-
"""F0-F4 一键编排器。

把原先需要人工逐条执行的步骤串成一条链路：

    preflight -> init-run -> F0/F1 自动登记 -> F2 输入+stage3 -> F3 输入+stage4
    -> F4 分层执行 -> compose-f4 -> run-f4 -> validate-run -> index

设计边界：
- 只调用 qualityflow 内的工具与适配器，不修改业务仓库；
- 门禁结论为 block 属于正常业务结论，继续完成后续校验与索引，最终退出码 1；
- 配置缺失、环境不可用、前置不满足属于执行错误，立即 fail-close；
- ``manual`` 用例永不代跑，``--auto-manual`` 只影响文档型闸口，不影响测试取证。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adapters.f2_pr_selfcheck.common import read_json, read_yaml, write_json  # noqa: E402

STATE_FILE = "orchestration.json"
STEP_ORDER = ["preflight", "init-run", "F0", "F1", "F2", "F3", "F4-execute", "F4-compose", "F4-judge", "validate-run", "index"]


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _run(cmd: list[str], cwd: Path | None = None, timeout: int = 3600) -> tuple[int, str]:
    """执行外部命令，返回（退出码，合并输出）。"""
    try:
        completed = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return completed.returncode, (completed.stdout or "") + (completed.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, f"命令超时（>{timeout}s）：{' '.join(cmd)}"
    except Exception as exc:  # noqa: BLE001
        return 125, f"命令无法执行：{exc}"


def _git(repo: Path, *args: str) -> str:
    code, out = _run(["git", "-C", str(repo), *args], timeout=60)
    return out.strip() if code == 0 else ""


def collect_environment(repo: Path) -> dict[str, Any]:
    """采集环境指纹：提交、工作树、主机与工具版本。"""
    commit = _git(repo, "rev-parse", "HEAD")
    status_text = _git(repo, "status", "--porcelain")
    dirty_count = len([line for line in status_text.splitlines() if line.strip()])
    fingerprint_source = "|".join(
        [commit, str(dirty_count), platform.node(), platform.python_version(), datetime.now().strftime("%Y-%m-%d")]
    )
    fingerprint = f"qf-{datetime.now().strftime('%Y%m%d')}-{hashlib.sha256(fingerprint_source.encode('utf-8')).hexdigest()[:12]}"
    return {
        "commit": commit,
        "working_tree": "clean" if dirty_count == 0 else "dirty",
        "dirty_count": dirty_count,
        "fingerprint": fingerprint,
        "host": platform.node(),
        "captured_at": _now(),
    }


def _ownership() -> dict[str, str]:
    path = ROOT / "config" / "ownership.yaml"
    if not path.is_file():
        return {}
    data = read_yaml(path)
    return {str(key): str(value) for key, value in ((data.get("run_roles") or {}).items())}


def _module_config(module_id: str) -> dict[str, Any]:
    path = ROOT / "config" / "modules" / f"{module_id}.yaml"
    return read_yaml(path) if path.is_file() else {}


class Orchestrator:
    """按步骤推进的编排器，支持 dry-run 与断点续跑。"""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.repo = Path(args.repo_root).resolve()
        self.module_id = args.module
        self.module = _module_config(self.module_id)
        self.roles = _ownership()
        self.environment = collect_environment(self.repo) if self.repo.is_dir() else {}
        self.run_dir = Path(args.run_dir).resolve() if args.run_dir else None
        self.steps: list[dict[str, Any]] = []
        self.fatal = False

    # -- 状态 ---------------------------------------------------------

    def _state_path(self) -> Path | None:
        return (self.run_dir / STATE_FILE) if self.run_dir else None

    def _load_state(self) -> dict[str, Any]:
        path = self._state_path()
        if path and path.is_file():
            try:
                return read_json(path)
            except Exception:  # noqa: BLE001
                return {}
        return {}

    def _save_state(self, extra: dict[str, Any] | None = None) -> None:
        path = self._state_path()
        if not path:
            return
        state = {
            "version": "1.0",
            "change_id": self.args.change_id,
            "module": self.module_id,
            "commit": self.environment.get("commit"),
            "started_at": self._load_state().get("started_at") or _now(),
            "updated_at": _now(),
            "decided_by": "auto-policy" if self.args.auto_manual else "manual",
            "steps": self.steps,
            **(extra or {}),
        }
        write_json(path, state)

    def _record(self, step: str, status: str, message: str, *, exit_code: int | None = None) -> None:
        self.steps.append(
            {
                "step": step,
                "status": status,
                "message": message,
                "exit_code": exit_code,
                "at": _now(),
            }
        )
        print(f"[run-all][{step}] {status} | {message}")
        self._save_state()

    def _done(self, step: str) -> bool:
        if not self.args.resume_from:
            return False
        if step == self.args.resume_from:
            return False
        try:
            return STEP_ORDER.index(step) < STEP_ORDER.index(self.args.resume_from)
        except ValueError:
            return False

    # -- 步骤 ---------------------------------------------------------

    def step_preflight(self) -> None:
        if self._done("preflight"):
            return
        problems: list[str] = []
        if not self.repo.is_dir():
            problems.append(f"业务仓库不存在：{self.repo}")
        if not self.environment.get("commit"):
            problems.append("无法获取当前提交（git 不可用或仓库无效）")
        if self.args.commit and self.environment.get("commit") and not self.environment["commit"].startswith(self.args.commit):
            problems.append(f"指定提交 {self.args.commit} 与仓库 HEAD 不一致")
        if not self.module:
            problems.append(f"模块配置不存在：config/modules/{self.module_id}.yaml")
        for role in ("author", "reviewer", "approver"):
            if not self.roles.get(role):
                problems.append(f"ownership.yaml 缺少 run_roles.{role}")
        if self.environment.get("working_tree") == "dirty" and self.args.mode == "formal":
            problems.append("正式模式要求工作树干净，当前为 dirty")
        if problems:
            self.fatal = True
            self._record("preflight", "failed", "；".join(problems))
            return
        self._record(
            "preflight",
            "passed",
            f"提交 {self.environment['commit'][:7]}，工作树 {self.environment['working_tree']}，"
            f"环境指纹 {self.environment['fingerprint']}",
        )

    def step_init_run(self) -> None:
        if self._done("init-run"):
            return
        if self.args.run_dir:
            target = Path(self.args.run_dir).resolve()
            if (target / "run-manifest.json").is_file():
                self.run_dir = target
                self._record("init-run", "skipped", f"复用既有运行目录 {target}")
                return
        if self.fatal:
            return
        from qualityflow import init_run  # 延迟导入，避免循环依赖

        run_root = Path(self.args.runs_root).resolve()
        namespace = SimpleNamespace(
            change_id=self.args.change_id,
            title=self.args.title or f"{self.module_id} 自动验证 {self.args.change_id}",
            module=self.module_id,
            risk_level=self.args.risk_level,
            commit=self.environment["commit"],
            base_commit=self.args.base_commit or f"{self.environment['commit']}~1",
            working_tree=self.environment["working_tree"],
            diff_hash=None,
            working_tree_summary=f"{self.environment['dirty_count']} 项未提交变更（自动采集）"
            if self.environment["dirty_count"]
            else "工作树干净（自动采集）",
            environment_name=self.args.environment_name,
            environment_fingerprint=self.environment["fingerprint"],
            author=self.roles.get("author") or "author",
            executor=self.roles.get("executor") or self.roles.get("author") or "executor",
            reviewer=self.roles.get("reviewer") or "reviewer",
            approver=self.roles.get("approver") or "approver",
            created_by="run-all",
            run_id=None,
        )
        code = int(init_run(namespace))
        if code != 0:
            self.fatal = True
            self._record("init-run", "failed", "初始化运行目录失败", exit_code=code)
            return
        change_dir = run_root / self.args.change_id
        candidates = sorted([item for item in change_dir.iterdir() if item.is_dir()]) if change_dir.is_dir() else []
        if not candidates:
            self.fatal = True
            self._record("init-run", "failed", f"未找到生成的运行目录：{change_dir}")
            return
        self.run_dir = candidates[-1]
        self._record("init-run", "passed", f"运行目录 {self.run_dir}")

    def _generate_stage(self, flow_id: str) -> None:
        step = flow_id
        if self._done(step) or self.fatal or not self.run_dir:
            return
        from adapters.autogen_stages import generate_stage

        try:
            output = generate_stage(self.run_dir, flow_id)
        except Exception as exc:  # noqa: BLE001
            self.fatal = True
            self._record(step, "error", f"自动登记失败：{exc}")
            return
        outcome = output.get("outcome", "generated")
        status = "passed" if outcome in {"pass", "generated"} else "block"
        self._record(step, status, f"自动登记完成，结论 {outcome}")
        if flow_id in {"F0", "F1"} and outcome != "pass":
            # F0/F1 是后续阶段的前置，不允许带病继续。
            self.fatal = True
            self._record(step, "failed", f"{flow_id} 自动登记未通过，后续阶段不可继续")

    def step_f2(self) -> None:
        if self._done("F2") or self.fatal or not self.run_dir:
            return
        from adapters.autogen_stages import generate_f2_inputs
        from adapters.f2_pr_selfcheck.runner import run_stage3

        inputs = generate_f2_inputs(self.run_dir)
        namespace = SimpleNamespace(
            run_dir=str(self.run_dir),
            mode=self.args.stage_mode,
            repo_root=str(self.repo),
            base_commit=self.args.base_commit,
            head_commit=self.environment.get("commit"),
            profile=None,
            pr_url=None,
            pr_metadata_file=inputs["inputs"][0],
            external_review_file=self.args.external_review_file,
            external_review_provider=self.args.external_review_provider,
            self_review_file=inputs["inputs"][1],
            scan_full_semgrep=False,
            validate_only=False,
        )
        code = int(run_stage3(namespace))
        message = "阶段3执行完成" if code == 0 else "阶段3存在未通过检查，结论按门禁事实登记"
        self._record("F2", "passed" if code == 0 else "block", message, exit_code=code)

    def step_f3(self) -> None:
        if self._done("F3") or self.fatal or not self.run_dir:
            return
        from adapters.autogen_stages import generate_f3_inputs
        from adapters.f3_independent_review.runner import run_stage4

        inputs = generate_f3_inputs(self.run_dir)
        namespace = SimpleNamespace(
            run_dir=str(self.run_dir),
            profile=None,
            repo_root=str(self.repo),
            reviewer=inputs.get("reviewer"),
            review_checklist_file=inputs["inputs"][0],
            review_decision_file=inputs["inputs"][1],
            codeql_preview=False,
            validate_only=False,
        )
        code = int(run_stage4(namespace))
        message = "阶段4执行完成" if code == 0 else "阶段4存在未通过检查，结论按门禁事实登记"
        self._record("F3", "passed" if code == 0 else "block", message, exit_code=code)

    def step_f4_execute(self) -> None:
        if self._done("F4-execute") or self.fatal or not self.run_dir:
            return
        from adapters.f4_layered_verification.layer_runner import run_layers, normalize_layers

        layers = normalize_layers(self.args.layers)
        namespace = SimpleNamespace(
            run_dir=str(self.run_dir),
            layer=",".join(layers),
            case="",
            test_manifest=None,
            timeout=self.args.test_timeout,
        )
        code = int(run_layers(namespace))
        self._record(
            "F4-execute",
            "passed" if code == 0 else "failed",
            f"层级 {', '.join(layers)} 执行完成（非 0 表示存在失败或未解析结果）",
            exit_code=code,
        )

    def step_f4_compose(self) -> None:
        if self._done("F4-compose") or self.fatal or not self.run_dir:
            return
        from tools.compose_f4_inputs import compose, load_env_file

        try:
            environment = (
                load_env_file(Path(self.args.env_file))
                if getattr(self.args, "env_file", None)
                else None
            )
            summary = compose(
                self.run_dir,
                module_id=self.module_id,
                refresh_environment=self.args.refresh_environment,
                env=environment,
            )
        except Exception as exc:  # noqa: BLE001
            self.fatal = True
            self._record("F4-compose", "error", f"组装输入失败：{exc}")
            return
        self._record(
            "F4-compose",
            "passed",
            f"用例 {summary['executed_cases']}/{summary['cases']} 有结果，断言 {summary['assertions']}，缺陷 {summary['defects']}",
        )

    def step_f4_judge(self) -> None:
        if self._done("F4-judge") or self.fatal or not self.run_dir:
            return
        from adapters.f4_layered_verification.runner import run_f4

        namespace = SimpleNamespace(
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
            validate_only=False,
        )
        code = int(run_f4(namespace))
        stage_dir = self.run_dir / "stages" / "f4-layered-verification"
        outcome = ""
        result_path = stage_dir / "result.json"
        if result_path.is_file():
            try:
                outcome = str(read_json(result_path).get("outcome") or "")
            except Exception:  # noqa: BLE001
                outcome = ""
        self._record("F4-judge", "passed" if code == 0 else "block", f"G4 结论 {outcome or '未生成'}", exit_code=code)

    def step_validate(self) -> None:
        if self._done("validate-run") or self.fatal or not self.run_dir:
            return
        code, out = _run([sys.executable, str(ROOT / "tools" / "qualityflow.py"), "validate-run", str(self.run_dir)])
        message = "运行清单与阶段结果校验通过" if code == 0 else out.strip().splitlines()[-1][:300] if out.strip() else "校验失败"
        self._record("validate-run", "passed" if code == 0 else "failed", message, exit_code=code)
        if code != 0:
            self.fatal = True

    def step_index(self) -> None:
        if self._done("index") or self.fatal:
            return
        code, out = _run([sys.executable, str(ROOT / "tools" / "qualityflow.py"), "index"])
        self._record("index", "passed" if code == 0 else "failed", "索引已重建" if code == 0 else out[-300:], exit_code=code)

    # -- 主流程 -------------------------------------------------------

    def run(self) -> int:
        plan = [item for item in STEP_ORDER if not self._done(item)]
        if self.args.dry_run:
            print("[run-all] dry-run，将执行以下步骤：")
            for item in plan:
                print(f"  - {item}")
            print(f"  运行目录：{self.run_dir or (Path(self.args.runs_root) / self.args.change_id)}")
            print(f"  环境指纹：{self.environment.get('fingerprint')}")
            print(f"  角色：{self.roles}")
            return 0
        self._record("plan", "started", f"步骤顺序：{', '.join(plan)}")
        self.step_preflight()
        self.step_init_run()
        self._generate_stage("F0")
        self._generate_stage("F1")
        self.step_f2()
        self.step_f3()
        self.step_f4_execute()
        self.step_f4_compose()
        self.step_f4_judge()
        self.step_validate()
        self.step_index()
        self._save_state({"finished_at": _now(), "fatal": self.fatal})
        return self.exit_code()

    def exit_code(self) -> int:
        if self.fatal:
            return 2
        blocks = [item for item in self.steps if item["status"] == "block"]
        if blocks:
            return 1
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="F0-F4 一键编排")
    parser.add_argument("--change-id", required=True)
    parser.add_argument("--module", required=True)
    parser.add_argument("--risk-level", required=True, choices=["P0", "P1", "P2", "P3"])
    parser.add_argument("--title", default="")
    parser.add_argument("--repo-root", default=str(ROOT.parent / "prop_new"))
    parser.add_argument("--runs-root", default=str(ROOT / "runs"))
    parser.add_argument("--run-dir", default=None, help="复用既有运行目录，不重新初始化")
    parser.add_argument("--commit", default=None, help="期望提交；与仓库 HEAD 不一致时 preflight 失败")
    parser.add_argument("--base-commit", default=None)
    parser.add_argument("--environment-name", default="local")
    parser.add_argument("--mode", choices=["shadow", "formal"], default="shadow")
    parser.add_argument("--stage-mode", choices=["local-diff", "pull-request"], default="pull-request")
    parser.add_argument("--layers", default="all", help="F4 执行层级，逗号分隔或 all")
    parser.add_argument("--test-timeout", type=int, default=1800)
    parser.add_argument("--external-review-file", default=None)
    parser.add_argument("--external-review-provider", choices=["coderabbit", "cnb-codebuddy"], default=None)
    parser.add_argument("--refresh-environment", action="store_true")
    parser.add_argument(
        "--env-file",
        default=None,
        help="显式加载 .env；F4 环境/账号探测读取其中的实际地址、只读库和凭据变量",
    )
    parser.add_argument("--auto-manual", action="store_true", help="文档型闸口使用 auto-policy 结论，并显式标注")
    parser.add_argument("--resume-from", default=None, choices=STEP_ORDER)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    orchestrator = Orchestrator(args)
    code = orchestrator.run()
    print(f"[run-all] 结束：退出码 {code}（0 通过/1 门禁阻断/2 执行错误）")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
