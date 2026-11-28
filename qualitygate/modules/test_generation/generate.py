#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多类型测试生成统一入口；实际生成逻辑位于 generators/<type>/。"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from generators import GENERATION_TYPES, generator_for


SUPPORTED_TYPES = set(GENERATION_TYPES)


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"无法读取 JSON：{path}：{exc}") from exc


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def validate_request(request: Any, repo: Path, generation_type: str) -> tuple[list[str], list[dict[str, Any]]]:
    if not isinstance(request, dict):
        raise ValueError("生成请求顶层必须是 JSON 对象")
    generator = generator_for(generation_type)
    project = request.get("project")
    if not isinstance(project, dict) or not str(project.get("id") or "").strip():
        raise ValueError("project.id 必须提供项目标识")
    generator.validate(request)
    source_records = collect_sources(request, repo)
    return [], source_records


def collect_sources(request: dict[str, Any], repo: Path) -> list[dict[str, Any]]:
    """校验并摘要需求、实现源码、现有测试和项目约定等来源。"""
    records: list[dict[str, Any]] = []
    groups = ("requirement_sources", "implementation_sources", "existing_test_sources", "project_conventions")
    for group in groups:
        values = request.get(group, []) or []
        if not isinstance(values, list):
            raise ValueError(f"{group} 必须是数组")
        for item in values:
            if not isinstance(item, dict) or not item.get("path"):
                raise ValueError(f"{group} 中每项都必须包含 path")
            source = (repo / str(item["path"])).resolve()
            try:
                source.relative_to(repo.resolve())
            except ValueError as exc:
                raise ValueError(f"来源文件必须位于目标仓库内：{item['path']}") from exc
            if not source.is_file():
                raise ValueError(f"来源文件不存在：{source}")
            records.append({
                "category": group,
                "kind": str(item.get("kind") or "unspecified"),
                "path": source.relative_to(repo.resolve()).as_posix(),
                "sha256": sha256(source),
                "requirement_ids": item.get("requirement_ids", []),
            })
    if not request.get("requirement_sources"):
        raise ValueError("至少提供一项 requirement_sources，避免脱离需求生成测试")
    if not request.get("implementation_sources"):
        raise ValueError("至少提供一项 implementation_sources，目标源码用于确定实际 API 和构造方式")
    return records


def generate(args: argparse.Namespace) -> int:
    generator = generator_for(args.type)
    repo = Path(args.repo_root).resolve()
    request_path = Path(args.request).resolve()
    if not repo.is_dir():
        raise ValueError(f"仓库目录不存在：{repo}")
    request_bytes = request_path.read_bytes()
    request = json.loads(request_bytes.decode("utf-8"))
    profile_source = None
    if args.profile:
        profile_path = Path(args.profile).resolve()
        external_profile = load_json(profile_path)
        if not isinstance(external_profile, dict):
            raise ValueError("外部 profile 必须是 JSON 对象")
        inline_profile = request.get("profile", {}) or {}
        request["profile"] = {**external_profile, **inline_profile}
        profile_source = {"path": str(profile_path), "sha256": sha256(profile_path)}
    _, source_records = validate_request(request, repo, args.type)
    framework = request["profile"]["framework"]
    rendered, case_statuses = generator.render(request)
    relative_output = Path(str(request["profile"]["output_file"]))
    if relative_output.is_absolute() or ".." in relative_output.parts:
        raise ValueError("output_file 必须是仓库内相对路径，且不能包含 ..")
    output_path = (repo / relative_output).resolve()
    try:
        output_path.relative_to(repo)
    except ValueError as exc:
        raise ValueError("生成文件必须位于目标仓库内") from exc
    if output_path.exists() and not args.force:
        raise FileExistsError(f"目标文件已存在；如确认覆盖请传 --force：{output_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rendered, encoding="utf-8")
    report_path = Path(args.report).resolve() if args.report else output_path.with_suffix(output_path.suffix + ".generation.json")
    report = {
        "schema_version": "1.0",
        "generation_type": args.type,
        "project_id": request["project"]["id"],
        "module_id": request.get("module", {}).get("id"),
        "framework": framework,
        "request_path": str(request_path),
        "request_sha256": hashlib.sha256(request_bytes).hexdigest(),
        "generated_at": now_iso(),
        "output_file": str(output_path),
        "output_sha256": sha256(output_path),
        "sources": source_records,
        "profile_source": profile_source,
        "cases": case_statuses,
        "summary": {
            "total": len(case_statuses),
            "generated": sum(item["status"] == "generated" for item in case_statuses),
            "scaffolded_disabled": sum(item["status"] == "scaffolded-disabled" for item in case_statuses),
        },
        "warning": "generated 表示按显式测试步骤和断言生成代码，不代表测试已编译或通过；scaffolded-disabled 必须补充实现后再启用。",
    }
    write_json(report_path, report)
    print(f"[已生成] {output_path}")
    print(f"[生成记录] {report_path}")
    print(f"[用例] {report['summary']['generated']} 可运行代码 / {report['summary']['scaffolded_disabled']} 待补齐禁用脚手架")
    return 0


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description="按需求来源、实现源码和结构化测试用例生成测试草稿")
    cli.add_argument("--type", required=True, choices=sorted(SUPPORTED_TYPES), help="生成类型；未实现模块会明确拒绝")
    cli.add_argument("--request", required=True, help="生成请求 JSON")
    cli.add_argument("--repo-root", required=True, help="目标项目仓库根目录")
    cli.add_argument("--profile", help="可选外部技术栈 profile JSON；请求中的 profile 字段优先")
    cli.add_argument("--report", help="生成记录 JSON 的路径")
    cli.add_argument("--force", action="store_true", help="覆盖已存在的生成文件")
    return cli


if __name__ == "__main__":
    try:
        raise SystemExit(generate(parser().parse_args()))
    except Exception as exc:
        print(f"[生成失败] {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2)
