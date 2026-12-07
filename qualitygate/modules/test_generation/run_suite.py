#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 suite-manifest 一次生成全部已规划测试类型。"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from suite_common import load_json, now_iso, sha256, write_json


def load_generator_module():
    script = ROOT / "generate.py"
    spec = importlib.util.spec_from_file_location("test_generation_generate", script)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def run_suite(manifest_path: Path, *, force: bool = False) -> dict:
    manifest = load_json(manifest_path)
    if manifest.get("schema_version") != "1.0":
        raise ValueError("suite-manifest schema_version 必须为 1.0")
    generator = load_generator_module()
    results = []
    for item in manifest.get("requests", []):
        layer = str(item["layer"])
        request_file = Path(str(item["request_file"])).resolve()
        report_file = Path(str(item["report_file"])).resolve()
        args = argparse.Namespace(
            type=layer,
            request=str(request_file),
            repo_root=str(manifest["repo_root"]),
            profile=None,
            report=str(report_file),
            force=force,
        )
        generator.generate(args)
        output_file = Path(str(item["output_file"])).resolve()
        results.append({
            "layer": layer,
            "request_file": str(request_file),
            "output_file": str(output_file),
            "output_sha256": sha256(output_file) if output_file.exists() else None,
            "report_file": str(report_file),
            "report_sha256": sha256(report_file) if report_file.exists() else None,
        })
    result = {
        "schema_version": "1.0",
        "generated_at": now_iso(),
        "manifest": str(manifest_path),
        "total": len(results),
        "results": results,
        "warning": "测试文件已生成不代表已执行通过；执行证据由 verify_coverage.py 汇总。",
    }
    output = manifest_path.parent / "suite-generation-result.json"
    write_json(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="根据 suite-manifest 生成五类测试")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    result = run_suite(Path(args.manifest).resolve(), force=args.force)
    print(f"[套件生成完成] {result['total']} 类测试")
    print(f"[结果] {Path(args.manifest).resolve().parent / 'suite-generation-result.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
