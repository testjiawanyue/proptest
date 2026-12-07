# -*- coding: utf-8 -*-
"""F4 分层测试执行器（L0-L5 通用）。

与 ``l1_runner`` 的区别：本模块按 ``--layer`` 选择清单用例，并按 ``runner``
字段分发执行与结果解析，不再把层硬编码为 L1。这是自动化链路的第一环：
清单里已登记的 ``command`` 由本模块真正执行，并落标准证据。

证据布局::

    evidence/f4/<case_id>/
    ├─ command.log      # 命令、cwd、退出码、耗时、stdout/stderr
    ├─ meta.json        # 本模块归一化后的用例结果
    └─ artifacts/       # JUnit XML、TAP、脚本断言 JSON、截图等

设计原则：
- 只执行清单里已配置的用例，不猜测、不补造测试；
- ``manual`` 与 ``qualityflow-artifact`` 不执行，按语义记 ``not_run``；
- 命令退出 0 但没有可用断言证据时记 ``error``，不得写成通过；
- 证据只写运行目录，摘要绑定 run_id/change_id/commit。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]

# 允许的层级名；L0-lite / L4-lite 是 P2/P3 的精简层，单独识别。
LAYER_NAMES = ["L0", "L0-lite", "L1", "L2", "L3", "L4", "L4-lite", "L5"]
LAYER_ALIASES = {name.lower(): name for name in LAYER_NAMES}
DEFAULT_LAYERS = ["L1"]

# 需要脚本自证断言（产出 assertions.json）的执行器类型。
ASSERTION_RUNNERS = {"tsx-runtime", "api-contract", "file-inspection"}
# 不执行的执行器类型及其语义。
NON_EXECUTING_RUNNERS = {
    "manual": "人工执行项，自动化链路不代跑，按未执行登记",
    "qualityflow-artifact": "承接上游阶段产物，不重复执行",
}


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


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


def normalize_layers(value: str | None) -> list[str]:
    """把 ``--layer`` 参数解析为规范层名列表；``all`` 表示清单内全部层。"""
    if not value or not str(value).strip():
        return list(DEFAULT_LAYERS)
    text = str(value).strip()
    if text.lower() == "all":
        return list(LAYER_NAMES)
    result: list[str] = []
    for part in text.split(","):
        key = part.strip().lower()
        if not key:
            continue
        if key not in LAYER_ALIASES:
            raise ValueError(f"未知层级：{part.strip()}（可选：{', '.join(LAYER_NAMES)}）")
        layer = LAYER_ALIASES[key]
        if layer not in result:
            result.append(layer)
    return result or list(DEFAULT_LAYERS)


def _parse_junit_dir(paths: list[Path]) -> dict[str, Any]:
    from .adapters.junit_adapter import parse_junit

    totals = {"total": 0, "passed": 0, "failed": 0, "error": 0, "skipped": 0}
    messages: list[str] = []
    for path in paths:
        parsed = parse_junit(path)
        counts = parsed.get("counts", {}) or {}
        for key in totals:
            if key == "total":
                totals["total"] += int(counts.get("total", 0) or 0)
            else:
                totals[key] += int(counts.get(key, 0) or 0)
        if parsed.get("status") in {"failed", "error"}:
            failing_cases = [
                case for case in parsed.get("cases", []) or []
                if str(case.get("status") or "") in {"failed", "error"}
            ]
            if failing_cases:
                for case in failing_cases[:5]:
                    detail = " ".join(str(case.get("message") or "").split())
                    messages.append(
                        f"{path.name}:{case.get('name') or case.get('case_id') or 'unknown'}: {detail[:300]}"
                    )
            else:
                messages.append(f"{path.name}:{parsed.get('message')}")
    return {"counts": totals, "messages": messages}


def _report_baseline(
    source_dirs: list[Path], pattern: str
) -> dict[Path, tuple[int, int]]:
    """记录执行前已存在的报表状态，用于排除上一轮遗留的旧报表。

    用「执行前快照」取代时间戳宽限：只要文件在执行前就已存在，且大小与 mtime
    均未变化，即判定为旧报表。早先的 ``mtime < started - 5`` 写法有两个问题：
    一是 ``-5`` 秒宽限会把上一次执行刚写出的失败报表放进本次，
    二是依赖时钟精度，跨机器/跨文件系统并不可靠。
    """
    baseline: dict[Path, tuple[int, int]] = {}
    for source_dir in source_dirs:
        if not source_dir.is_dir():
            continue
        for source in source_dir.glob(pattern):
            if not source.is_file():
                continue
            try:
                stat = source.stat()
            except OSError:
                continue
            baseline[source.resolve()] = (stat.st_mtime_ns, stat.st_size)
    return baseline


def _fresh_reports(
    source_dirs: list[Path], pattern: str, baseline: dict[Path, tuple[int, int]]
) -> list[Path]:
    """挑出本次执行新产生或被重写的报表文件，并按真实路径去重。

    去重是必须的：``_surefire_dirs`` 里显式列出的目录可能同时被通配符命中，
    同一份 XML 被收集两次会导致测试数、错误数翻倍。
    """
    fresh: list[Path] = []
    seen: set[Path] = set()
    for source_dir in source_dirs:
        if not source_dir.is_dir():
            continue
        for source in sorted(source_dir.glob(pattern)):
            if not source.is_file():
                continue
            key = source.resolve()
            if key in seen:
                continue
            previous = baseline.get(key)
            if previous is not None:
                try:
                    stat = source.stat()
                except OSError:
                    continue
                if (stat.st_mtime_ns, stat.st_size) == previous:
                    continue
            seen.add(key)
            fresh.append(source)
    return fresh


def _class_keys(stem: str) -> set[str]:
    """从 JUnit 报表文件名提取可匹配的类名候选项。

    Surefire 命名形如 ``TEST-com.ruoyi.prop.returns.document.FooTest.xml``，
    内部类为 ``...FooTest$Bar.xml``，因此同时给出末段完整名与外部类名。
    """
    name = stem[len("TEST-") :] if stem.startswith("TEST-") else stem
    name = name.rsplit(".", 1)[-1]
    keys = {name}
    if "$" in name:
        keys.add(name.split("$", 1)[0])
    return keys


def _test_class_filter(command: list[str]) -> set[str] | None:
    """从 ``-Dtest=A,B`` 或 ``--test`` 参数解析目标用例类/文件，用于过滤报表。"""
    names: set[str] = set()
    for index, item in enumerate(command):
        value = ""
        if item.startswith("-Dtest="):
            value = item.split("=", 1)[1]
        elif item in {"--test", "-t"} and index + 1 < len(command):
            value = command[index + 1]
        if not value:
            continue
        for part in value.replace("+", ",").split(","):
            part = part.strip()
            if not part:
                continue
            part = part.split("#", 1)[0]
            if part.endswith(".mjs") or part.endswith(".js") or part.endswith(".ts"):
                names.add(Path(part).stem)
            else:
                names.add(part.rsplit(".", 1)[-1])
    return names or None


def _copy_files(files: list[Path], target_dir: Path) -> list[Path]:
    """把报表文件复制到证据目录；同名文件只保留一份，避免重复计数。"""
    copied: list[Path] = []
    if not files:
        return copied
    target_dir.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    for source in files:
        if source.name in seen:
            continue
        target = target_dir / source.name
        try:
            shutil.copy2(source, target)
        except Exception:  # noqa: BLE001
            continue
        seen.add(source.name)
        copied.append(target)
    return copied


def _surefire_dirs(cwd: Path) -> list[Path]:
    """按常见约定定位 Surefire/Gradle 测试报告目录，并按真实路径去重。"""
    candidates = [
        cwd / "target" / "surefire-reports",
        cwd / "ruoyi-prop" / "target" / "surefire-reports",
    ]
    # 不截断：clean 之后模块目录可能本轮才出现，截断会漏掉目标模块。
    candidates.extend(sorted(cwd.glob("*/target/surefire-reports")))
    seen: set[Path] = set()
    result: list[Path] = []
    for item in candidates:
        if not item.is_dir():
            continue
        key = item.resolve()
        if key in seen:
            continue
        seen.add(key)
        result.append(key)
    return result


def _merge_report_dirs(before: list[Path], after: list[Path]) -> list[Path]:
    """合并执行前后的报表目录列表，保留执行后才出现的目录。"""
    merged: list[Path] = []
    seen: set[Path] = set()
    for item in [*before, *after]:
        try:
            key = item.resolve()
        except OSError:
            key = item
        if key in seen:
            continue
        seen.add(key)
        merged.append(key)
    return merged


def _collect_assertions(evidence_dir: Path) -> dict[str, Any] | None:
    """读取脚本产出的断言文件；缺失返回 None。"""
    for name in ("assertions.json", "result.json"):
        path = evidence_dir / name
        if not path.is_file():
            continue
        try:
            document = read_json(path)
        except Exception:  # noqa: BLE001
            continue
        items = document.get("assertions") if isinstance(document, dict) else None
        if isinstance(items, list) and items:
            return {"path": path, "document": document, "assertions": items}
    return None


def _assertion_status(items: list[dict[str, Any]]) -> tuple[str, str]:
    """按断言状态汇总用例状态：失败优先，其次未确认，最后未执行。"""
    statuses = [str(item.get("status") or "").strip().lower() for item in items]
    failed = [item for item, status in zip(items, statuses) if status == "failed"]
    errors = [item for item, status in zip(items, statuses) if status == "error"]
    unconfirmed = [item for item, status in zip(items, statuses) if status in {"unconfirmed", "blocked", ""}]
    not_run = [item for item, status in zip(items, statuses) if status == "not_run"]
    if failed:
        ids = ", ".join(str(item.get("assertion_id") or "?") for item in failed[:5])
        return "failed", f"{len(items)} 条断言，失败 {len(failed)} 条：{ids}"
    if errors:
        ids = ", ".join(str(item.get("assertion_id") or "?") for item in errors[:5])
        return "error", f"{len(items)} 条断言，执行错误 {len(errors)} 条：{ids}"
    if unconfirmed:
        ids = ", ".join(str(item.get("assertion_id") or "?") for item in unconfirmed[:5])
        return "unconfirmed", f"{len(items)} 条断言，未确认 {len(unconfirmed)} 条：{ids}"
    if not_run:
        return "not_run", f"{len(items)} 条断言全部未执行"
    return "passed", f"{len(items)} 条断言全部通过"


def _run_case(case: dict[str, Any], *, run_dir: Path, timeout: int) -> dict[str, Any]:
    """执行单个清单用例并归一化结果。"""
    case_id = str(case.get("case_id"))
    command = [str(item) for item in case.get("command") or []]
    runner = str(case.get("runner") or "")
    layer = str(case.get("layer") or "")
    evidence_dir = run_dir / "evidence" / "f4" / case_id
    # 每次执行都重建本用例证据目录：上一轮遗留的 assertions.json / tap.txt / JUnit XML
    # 如果留着，会被后来者当成"本次已取证"，甚至把没执行的断言读成通过。
    if evidence_dir.is_dir():
        shutil.rmtree(evidence_dir, ignore_errors=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    log_path = evidence_dir / "command.log"
    result: dict[str, Any] = {
        "case_id": case_id,
        "title": case.get("title"),
        "layer": layer,
        "runner": runner,
        "command": command,
        "cwd": str(case.get("cwd") or ""),
        "exit_code": None,
        "status": "error",
        "message": "",
        "evidence": [],
        "started_at": now_iso(),
    }

    if runner in NON_EXECUTING_RUNNERS:
        result["status"] = "not_run"
        result["message"] = NON_EXECUTING_RUNNERS[runner]
        result["finished_at"] = now_iso()
        write_json(evidence_dir / "meta.json", result)
        return result
    if not command:
        result["status"] = "not_run"
        result["message"] = "测试清单未配置命令，缺少执行器"
        result["finished_at"] = now_iso()
        write_json(evidence_dir / "meta.json", result)
        return result

    cwd = Path(str(case.get("cwd") or "")).resolve()
    if not cwd.is_dir():
        result["message"] = f"工作目录不存在：{cwd}"
        result["finished_at"] = now_iso()
        write_json(evidence_dir / "meta.json", result)
        return result

    env = {
        **os.environ,
        "PYTHONIOENCODING": "utf-8",
        # 脚本侧约定：按这些变量定位运行目录与证据目录，避免各自硬编码路径。
        "QF_RUN_DIR": str(run_dir),
        "QF_CASE_ID": case_id,
        "QF_EVIDENCE_DIR": str(evidence_dir),
        "QF_COMMIT": str(read_json(run_dir / "run-manifest.json").get("commit") or "")
        if (run_dir / "run-manifest.json").is_file()
        else "",
    }
    # 必须在外层命令启动之前抓取报表基线：执行后再抓会把本次产出的报表当成"已存在"。
    junit_dirs = _surefire_dirs(cwd) if runner in {"maven-junit", "gradle-junit"} else []
    junit_baseline = _report_baseline(junit_dirs, "TEST-*.xml") if junit_dirs else {}
    pytest_dirs = [cwd, cwd / "reports"] if runner == "pytest-playwright" else []
    pytest_baseline = _report_baseline(pytest_dirs, "junit*.xml") if pytest_dirs else {}
    started = time.time()
    # Windows 下 mvn 是 .CMD、npx 是 .CMD，直接 CreateProcess 会丢参数；
    # 统一交给 cmd /c 解析，并显式传 cwd，保证与手工执行一致。
    resolved_command = ["cmd", "/c", *command] if os.name == "nt" else command
    try:
        completed = subprocess.run(
            resolved_command,
            cwd=cwd,
            capture_output=True,
            timeout=timeout,
            env=env,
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
                f"runner: {runner}",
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
        {"type": "file", "path": str(log_path.relative_to(run_dir)), "description": f"{layer} 测试命令与输出日志"}
    )

    artifacts_dir = evidence_dir / "artifacts"
    parsed: dict[str, Any] = {}

    if runner in {"maven-junit", "gradle-junit"}:
        # 执行后重新枚举：clean 重跑时目标模块的 surefire 目录可能本轮才创建，
        # 沿用执行前的列表会漏掉本轮全部报表，误判成“没有测试结果”。
        reports = _merge_report_dirs(junit_dirs, _surefire_dirs(cwd))
        fresh = _fresh_reports(reports, "TEST-*.xml", junit_baseline)
        name_filter = _test_class_filter(command)
        selected = fresh
        if name_filter:
            selected = [item for item in fresh if _class_keys(item.stem) & name_filter]
            if fresh and not selected:
                # 有本次新报表但都不属于 -Dtest 指定的类：多半是用例改名或命令写错，
                # 不能把别的用例的结果冒充本次执行，按失败关闭处理。
                result["message"] = (
                    "按 -Dtest 过滤后无匹配报表（声明类："
                    f"{', '.join(sorted(name_filter))}；新报表 {len(fresh)} 个）"
                )
        copied = _copy_files(selected, artifacts_dir)
        for xml in copied:
            result["evidence"].append(
                {"type": "junit", "path": str(xml.relative_to(run_dir)), "description": "JUnit XML"}
            )
        parsed = _parse_junit_dir(copied) if copied else {"counts": {"total": 0, "passed": 0, "failed": 0, "error": 0, "skipped": 0}, "messages": ["未找到本次执行的 JUnit XML"]}
    elif runner == "node-test":
        tap_path = evidence_dir / "tap.txt"
        tap_path.write_text(stdout, encoding="utf-8")
        from .adapters.node_test_adapter import parse_node_test

        node_parsed = parse_node_test(tap_path)
        result["evidence"].append(
            {"type": "node-test", "path": str(tap_path.relative_to(run_dir)), "description": "Node test TAP 输出"}
        )
        counts = node_parsed.get("counts", {}) or {}
        parsed = {
            "counts": {
                "total": int(counts.get("total", 0) or 0),
                "passed": int(counts.get("passed", 0) or 0),
                "failed": int(counts.get("failed", 0) or 0),
                "error": 0,
                "skipped": int(counts.get("skipped", 0) or 0),
            },
            "messages": [node_parsed.get("message", "")] if node_parsed.get("status") != "passed" else [],
        }
    elif runner == "pytest-playwright":
        # Playwright/pytest 的断言在退出码与 JUnit XML 里；两者都不可用时不得判通过。
        copied = _copy_files(
            _fresh_reports(pytest_dirs, "junit*.xml", pytest_baseline), artifacts_dir
        )
        for xml in copied:
            result["evidence"].append(
                {"type": "junit", "path": str(xml.relative_to(run_dir)), "description": "pytest JUnit XML"}
            )
        parsed = _parse_junit_dir(copied) if copied else {"counts": {"total": 0, "passed": 0, "failed": 0, "error": 0, "skipped": 0}, "messages": []}
    elif runner in ASSERTION_RUNNERS:
        found = _collect_assertions(evidence_dir)
        if not found:
            result["status"] = "error"
            result["message"] = (
                "命令退出码 {code}，但未产出 evidence/f4/{case}/assertions.json，无法判定断言结果".format(
                    code=exit_code, case=case_id
                )
            )
            result["finished_at"] = now_iso()
            write_json(evidence_dir / "meta.json", result)
            return result
        for path in sorted(evidence_dir.glob("[!_]*")):
            if path.is_file() and path.name not in {"command.log", "meta.json"}:
                result["evidence"].append(
                    {"type": "api", "path": str(path.relative_to(run_dir)), "description": f"{case_id} 断言证据"}
                )
        status, message = _assertion_status([item for item in found["assertions"] if isinstance(item, dict)])
        if exit_code != 0 and status == "passed":
            # 断言文件与进程退出码同为执行协议的一部分。退出非 0 时即使断言
            # 全绿，也说明脚本发生未捕获异常、清理失败或协议实现不一致，不能判通过。
            status = "error"
            message = f"命令退出码 {exit_code}，但 assertions.json 全部通过；执行器退出协议不一致"
        result["status"] = status
        result["message"] = message
        result["assertions"] = found["assertions"]
        result["finished_at"] = now_iso()
        write_json(evidence_dir / "meta.json", result)
        return result
    else:
        result["status"] = "error"
        result["message"] = f"未支持的 runner 类型：{runner or '(空)'}"
        result["finished_at"] = now_iso()
        write_json(evidence_dir / "meta.json", result)
        return result

    counts = parsed.get("counts", {}) or {}
    result.update(
        {
            "tests": int(counts.get("total", 0) or 0),
            "failures": int(counts.get("failed", 0) or 0),
            "errors": int(counts.get("error", 0) or 0),
            "skipped": int(counts.get("skipped", 0) or 0),
        }
    )
    if result["message"]:
        result["status"] = "error"
    elif not result["tests"]:
        result["status"] = "error"
        result["message"] = "未解析到任何测试结果（tests=0）；退出码可靠时按退出码判定"
        if exit_code == 0 and runner == "pytest-playwright":
            # pytest 未生成 XML 但退出 0：仍不判通过，避免"没跑也通过"。
            result["message"] = "pytest 退出码为 0，但未产出 JUnit XML，无法证明用例真实执行"
    elif result["failures"] or result["errors"]:
        result["status"] = "failed"
        details = [str(item) for item in parsed.get("messages", []) or [] if str(item).strip()]
        result["failure_details"] = details
        detail_text = "；".join(details[:3])
        result["message"] = f"{result['tests']} 个测试，失败 {result['failures']}、错误 {result['errors']}"
        if detail_text:
            result["message"] += f"；{detail_text}"
    else:
        result["status"] = "passed"
        result["message"] = f"{result['tests']} 个测试全部通过（跳过 {result['skipped']}）"

    result["finished_at"] = now_iso()
    write_json(evidence_dir / "meta.json", result)
    return result


def run_layers(args: argparse.Namespace) -> int:
    """执行指定层级的清单用例并写入汇总。"""
    run_dir = Path(args.run_dir).resolve()
    if not (run_dir / "run-manifest.json").is_file():
        print(f"[错误] 运行目录缺少 run-manifest.json：{run_dir}", file=sys.stderr)
        return 2
    manifest = read_json(run_dir / "run-manifest.json")
    test_manifest_path = (
        Path(args.test_manifest).resolve()
        if getattr(args, "test_manifest", None)
        else run_dir / "config-snapshot" / "f4-test-manifest.json"
    )
    if not test_manifest_path.is_file():
        print(f"[错误] 测试清单不存在：{test_manifest_path}", file=sys.stderr)
        return 2
    test_manifest = read_json(test_manifest_path)
    try:
        layers = normalize_layers(getattr(args, "layer", None))
    except ValueError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2

    cases = [
        case
        for case in test_manifest.get("cases", [])
        if str(case.get("layer")) in layers and case.get("enabled", True) is not False
    ]
    if not cases:
        print(f"[layers] 清单中没有 {', '.join(layers)} 的启用用例")
        return 2

    timeout = int(getattr(args, "timeout", 900) or 900)
    only = [item.strip() for item in str(getattr(args, "case", "") or "").split(",") if item.strip()]
    if only:
        cases = [case for case in cases if str(case.get("case_id")) in only]
        if not cases:
            print(f"[layers] --case 指定的用例不在本次层级范围内：{', '.join(only)}")
            return 2

    print(f"[layers] 层级：{', '.join(layers)}；用例数：{len(cases)}")
    results: list[dict[str, Any]] = []
    for case in cases:
        result = _run_case(case, run_dir=run_dir, timeout=timeout)
        print(f"[{result['layer']}] {result['case_id']}: {result['status']} | {result.get('message')}")
        results.append(result)

    summary = {
        "version": "1.0",
        "run_id": manifest.get("run_id"),
        "change_id": manifest.get("change_id"),
        "commit": manifest.get("commit"),
        "environment_fingerprint": (manifest.get("environment") or {}).get("fingerprint"),
        "layers": layers,
        "captured_at": now_iso(),
        "cases": results,
    }
    write_json(run_dir / "evidence" / "f4" / "summary.json", summary)
    # 兼容既有 run-l1 的读取方：L1 汇总同时写一份到 evidence/l1/summary.json。
    if layers == ["L1"]:
        write_json(run_dir / "evidence" / "l1" / "summary.json", summary)

    executed = [item for item in results if item["status"] not in {"not_run"}]
    failed = [item["case_id"] for item in results if item["status"] in {"failed", "error"}]
    not_run = [item["case_id"] for item in results if item["status"] == "not_run"]
    print(
        f"[layers] 完成：执行 {len(executed)}/{len(results)}；"
        f"失败 {len(failed)}；未执行 {len(not_run)}"
        + (f"；失败用例：{', '.join(failed)}" if failed else "")
    )
    return 0 if not failed else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="按测试清单执行指定层级的 F4 用例")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--layer", default="L1", help="L0,L1,...,L5 逗号分隔；all 表示全部")
    parser.add_argument("--case", default="", help="仅执行指定 case_id，逗号分隔")
    parser.add_argument("--test-manifest")
    parser.add_argument("--timeout", type=int, default=900)
    return parser


if __name__ == "__main__":
    raise SystemExit(run_layers(build_parser().parse_args()))
