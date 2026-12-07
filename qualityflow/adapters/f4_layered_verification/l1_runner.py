# -*- coding: utf-8 -*-
"""L1 单元测试执行器。

F4 的 L1 用例在测试清单里已经有明确的命令（Maven JUnit / node --test），但此前
没有执行环节，layers.json 只能写 ``not_run``。本模块把清单里的命令真正跑起来，
把 JUnit XML 与 TAP 输出落到当前运行目录，并生成 L1 汇总：

    evidence/l1/<case_id>/{command.log, junit/*.xml | tap.txt, meta.json}
    evidence/l1/summary.json

设计原则：
- 只执行清单里已配置的用例，不猜测、不补造测试；
- 用例失败按失败关闭记 ``failed``，工具/环境问题记 ``error``，两者都不写成通过；
- 证据只写运行目录，摘要绑定 run_id/change_id/commit，便于 F4 复核。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _decode(value: Any) -> str:
    """控制台输出在中文 Windows 下可能是 GBK，先按 UTF-8 解，失败再回退。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    for encoding in ("utf-8", "gbk"):
        try:
            return value.decode(encoding)
        except UnicodeDecodeError:
            continue
    return value.decode("utf-8", errors="replace")


def _git_head(cwd: Path) -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, timeout=30
        )
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:  # noqa: BLE001
        return ""


def _reports_dirs(cwd: Path, command: list[str]) -> list[Path]:
    """定位 Surefire 报告目录：-pl 指定的模块优先，其次当前目录。"""
    dirs: list[Path] = []
    for index, token in enumerate(command):
        module = ""
        if token == "-pl" and index + 1 < len(command):
            module = command[index + 1].split(",")[0]
        elif token.startswith("-pl="):
            module = token.split("=", 1)[1].split(",")[0]
        if module:
            dirs.append(cwd / module / "target" / "surefire-reports")
    dirs.append(cwd / "target" / "surefire-reports")
    return dirs


def _copy_junit(reports_dirs: list[Path], target: Path, test_filter: str) -> list[Path]:
    """复制与 -Dtest 匹配的 Surefire XML，避免把同模块其他测试算进来。"""
    copied: list[Path] = []
    for reports_dir in reports_dirs:
        if not reports_dir.is_dir():
            continue
        for xml in sorted(reports_dir.glob("TEST-*.xml")):
            if test_filter and test_filter not in xml.name:
                continue
            target.mkdir(parents=True, exist_ok=True)
            destination = target / xml.name
            shutil.copy2(xml, destination)
            copied.append(destination)
        if copied:
            break
    return copied


def _parse_junit(paths: list[Path]) -> dict[str, Any]:
    tests = failures = errors = skipped = 0
    duration = 0.0
    failed_names: list[str] = []
    for path in paths:
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            errors += 1
            failed_names.append(f"{path.name}: XML 解析失败")
            continue
        suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
        for suite in suites:
            tests += int(suite.get("tests") or 0)
            failures += int(suite.get("failures") or 0)
            errors += int(suite.get("errors") or 0)
            skipped += int(suite.get("skipped") or 0)
            duration += float(suite.get("time") or 0)
            for case in suite.iter("testcase"):
                if case.find("failure") is not None or case.find("error") is not None:
                    failed_names.append(f"{case.get('classname')}.{case.get('name')}")
    return {
        "tests": tests,
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "duration_s": round(duration, 2),
        "failed_tests": failed_names,
    }


def _parse_tap(text: str) -> dict[str, Any]:
    tests = passed = failed = skipped = 0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# tests "):
            tests = int(stripped.split()[-1] or 0)
        elif stripped.startswith("# pass "):
            passed = int(stripped.split()[-1] or 0)
        elif stripped.startswith("# fail "):
            failed = int(stripped.split()[-1] or 0)
        elif stripped.startswith("# skipped "):
            skipped = int(stripped.split()[-1] or 0)
    if tests == 0 and (passed or failed):
        tests = passed + failed
    return {
        "tests": tests,
        "failures": failed,
        "errors": 0,
        "skipped": skipped,
        "duration_s": None,
        "failed_tests": [],
    }


def _test_filter(command: list[str]) -> str:
    for index, token in enumerate(command):
        if token == "-Dtest" and index + 1 < len(command):
            return command[index + 1]
        if token.startswith("-Dtest="):
            return token.split("=", 1)[1]
    return ""


def _run_case(case: dict[str, Any], *, run_dir: Path, timeout: int) -> dict[str, Any]:
    case_id = str(case.get("case_id"))
    command = [str(item) for item in case.get("command") or []]
    cwd = Path(str(case.get("cwd") or "")).resolve()
    runner = str(case.get("runner") or "")
    evidence_dir = run_dir / "evidence" / "l1" / case_id
    evidence_dir.mkdir(parents=True, exist_ok=True)
    log_path = evidence_dir / "command.log"

    result: dict[str, Any] = {
        "case_id": case_id,
        "title": case.get("title"),
        "runner": runner,
        "command": command,
        "cwd": str(cwd),
        "exit_code": None,
        "status": "error",
        "message": "",
        "evidence": [],
        "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    if not command:
        result["message"] = "测试清单未配置命令，缺少执行器"
        write_json(evidence_dir / "meta.json", result)
        return result
    if not cwd.is_dir():
        result["message"] = f"工作目录不存在：{cwd}"
        write_json(evidence_dir / "meta.json", result)
        return result

    started = time.time()
    # Windows 下 mvn 是 .CMD、node 可能被 shell 包装，直接 CreateProcess 会丢参数；
    # 统一交给 cmd /c 解析，并显式传 cwd，保证与手工执行一致。
    resolved_command = ["cmd", "/c", *command] if os.name == "nt" else command
    try:
        completed = subprocess.run(
            resolved_command,
            cwd=cwd,
            capture_output=True,
            timeout=timeout,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        stdout = _decode(completed.stdout)
        stderr = _decode(completed.stderr)
        exit_code = completed.returncode
    except subprocess.TimeoutExpired as exc:
        stdout = _decode(exc.stdout)
        stderr = _decode(exc.stderr)
        exit_code = 124
        result["message"] = f"执行超时（>{timeout}s）"
    except Exception as exc:  # noqa: BLE001
        stdout, stderr, exit_code = "", str(exc), 125
        result["message"] = f"无法启动测试命令：{exc}"
    elapsed = round(time.time() - started, 2)
    log_path.write_text(
        "\n".join(
            [
                f"$ {' '.join(command)}",
                f"cwd: {cwd}",
                f"exit_code: {exit_code}",
                f"elapsed_s: {elapsed}",
                "",
                "----- stdout -----",
                stdout,
                "----- stderr -----",
                stderr,
            ]
        ),
        encoding="utf-8",
    )

    result["exit_code"] = exit_code
    result["duration_s"] = elapsed
    result["commit"] = _git_head(cwd)
    result["evidence"].append(
        {"type": "file", "path": str(log_path.relative_to(run_dir)), "description": "L1 测试命令与输出日志"}
    )

    if runner == "node-test":
        tap_path = evidence_dir / "tap.txt"
        tap_path.write_text(stdout, encoding="utf-8")
        parsed = _parse_tap(stdout)
        result["evidence"].append(
            {"type": "node-test", "path": str(tap_path.relative_to(run_dir)), "description": "Node test TAP 输出"}
        )
    else:
        copied = _copy_junit(
            _reports_dirs(cwd, command), evidence_dir / "junit", _test_filter(command)
        )
        parsed = _parse_junit(copied) if copied else {"tests": 0, "failures": 0, "errors": 0, "skipped": 0, "failed_tests": []}
        for xml in copied:
            result["evidence"].append(
                {"type": "junit", "path": str(xml.relative_to(run_dir)), "description": "Surefire JUnit XML"}
            )
        if not copied:
            result["message"] = "未找到 Surefire XML；测试可能未真正执行"

    result.update(
        {
            "tests": parsed["tests"],
            "failures": parsed["failures"],
            "errors": parsed["errors"],
            "skipped": parsed["skipped"],
            "failed_tests": parsed.get("failed_tests", []),
        }
    )

    if result["message"]:
        result["status"] = "error"
    elif not parsed["tests"]:
        result["status"] = "error"
        result["message"] = "未执行任何测试（tests=0）"
    elif parsed["failures"] or parsed["errors"]:
        result["status"] = "failed"
        result["message"] = (
            f"{parsed['tests']} 个测试，失败 {parsed['failures']}、错误 {parsed['errors']}"
            + (f"；失败用例：{', '.join(parsed['failed_tests'][:5])}" if parsed.get("failed_tests") else "")
        )
    else:
        result["status"] = "passed"
        result["message"] = f"{parsed['tests']} 个测试全部通过（跳过 {parsed['skipped']}）"

    write_json(evidence_dir / "meta.json", result)
    return result


def run_l1(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).resolve()
    manifest = read_json(run_dir / "run-manifest.json")
    test_manifest_path = (
        Path(args.test_manifest).resolve()
        if getattr(args, "test_manifest", None)
        else run_dir / "config-snapshot" / "f4-test-manifest.json"
    )
    test_manifest = read_json(test_manifest_path)
    cases = [
        case
        for case in test_manifest.get("cases", [])
        if str(case.get("layer")) == "L1" and case.get("enabled", True) is not False
    ]
    if not cases:
        print("[L1] 测试清单没有启用的 L1 用例")
        return 2

    results: list[dict[str, Any]] = []
    for case in cases:
        result = _run_case(case, run_dir=run_dir, timeout=int(args.timeout))
        print(f"[L1] {result['case_id']}: {result['status']} | {result.get('message')}")
        results.append(result)

    summary = {
        "version": "1.0",
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "cases": results,
    }
    write_json(run_dir / "evidence" / "l1" / "summary.json", summary)

    failed = [item["case_id"] for item in results if item["status"] != "passed"]
    print(f"[L1] 完成：{len(results) - len(failed)}/{len(results)} 通过" + (f"；未通过：{', '.join(failed)}" if failed else ""))
    return 0 if not failed else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="执行测试清单中的 L1 单元测试")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--test-manifest")
    parser.add_argument("--timeout", type=int, default=900)
    return parser


if __name__ == "__main__":
    raise SystemExit(run_l1(build_parser().parse_args()))
