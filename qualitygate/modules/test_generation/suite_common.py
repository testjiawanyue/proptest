"""需求测试点目录、套件规划和覆盖报告共享工具。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


LAYERS = ("unit", "contract", "integration", "e2e", "resilience")
POINT_DISPOSITIONS = ("automated", "manual", "blocked", "out-of-scope")
RISK_LEVELS = ("P0", "P1", "P2", "P3")
SOURCE_GROUPS = ("requirement_sources", "implementation_sources", "existing_test_sources", "project_conventions")


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"无法读取 JSON：{path}：{exc}") from exc


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def resolve_repo(path: str | Path) -> Path:
    repo = Path(path).resolve()
    if not repo.is_dir():
        raise ValueError(f"仓库目录不存在：{repo}")
    return repo


def relative_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise ValueError(f"路径必须位于目标仓库内：{path}") from exc


def string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("应为字符串数组")
    result = [str(item).strip() for item in value if str(item).strip()]
    if len(result) != len(value):
        raise ValueError("数组中不能包含空值")
    return result


def source_roots(document: dict[str, Any], repo: Path) -> list[Path]:
    """读取文档显式授权的仓库外需求来源根目录。

    只有 requirement_sources 允许使用这些只读目录；实现源码、既有测试和
    项目约定仍必须位于目标仓库内，生成文件也始终限制在仓库内。
    """
    values = document.get("source_roots", []) or []
    if not isinstance(values, list):
        raise ValueError("source_roots 必须是数组")
    roots: list[Path] = []
    for item in values:
        if isinstance(item, str):
            raw_path = item
        elif isinstance(item, dict) and str(item.get("path") or "").strip():
            raw_path = str(item["path"])
        else:
            raise ValueError("source_roots 每项必须是路径字符串或包含 path 的对象")
        root = (repo / raw_path).resolve()
        if not root.is_dir():
            raise ValueError(f"source_roots 目录不存在：{root}")
        roots.append(root)
    return roots


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _requirement_id_list(item: dict[str, Any], *, required: bool) -> list[str]:
    values = item.get("requirement_ids", []) or []
    if not isinstance(values, list):
        raise ValueError("requirement_ids 必须是数组")
    result = [str(value).strip() for value in values]
    if any(not value for value in result):
        raise ValueError("requirement_ids 不能包含空值")
    if required and not result:
        raise ValueError("requirement_sources 每项必须填写 requirement_ids")
    return result


def source_records(document: dict[str, Any], repo: Path, *, require_implementation: bool = True) -> list[dict[str, Any]]:
    """校验并摘要目录中声明的需求、实现和既有测试来源。"""
    records: list[dict[str, Any]] = []
    allowed_roots = source_roots(document, repo)
    requirement_source_count = 0
    implementation_source_count = 0
    for group in SOURCE_GROUPS:
        values = document.get(group, []) or []
        if not isinstance(values, list):
            raise ValueError(f"{group} 必须是数组")
        for item in values:
            if not isinstance(item, dict) or not str(item.get("path") or "").strip():
                raise ValueError(f"{group} 中每项必须包含 path")
            source = (repo / str(item["path"])).resolve()
            repo_root = repo.resolve()
            outside_repo = not _is_within(source, repo_root)
            authorized_root: Path | None = None
            if outside_repo:
                if group != "requirement_sources":
                    raise ValueError(f"{group} 必须位于目标仓库内：{item['path']}")
                authorized_root = next((root for root in allowed_roots if _is_within(source, root)), None)
                if authorized_root is None:
                    raise ValueError(f"仓库外需求来源必须在 source_roots 中显式授权：{item['path']}")
            if not source.is_file():
                raise ValueError(f"来源文件不存在：{source}")
            requirement_ids = _requirement_id_list(item, required=(group == "requirement_sources"))
            if group == "requirement_sources":
                requirement_source_count += 1
            if group == "implementation_sources":
                implementation_source_count += 1
            records.append({
                "category": group,
                "kind": str(item.get("kind") or "unspecified"),
                "path": source.relative_to(repo_root).as_posix() if not outside_repo else source.as_posix(),
                "sha256": sha256(source),
                "requirement_ids": requirement_ids,
                "outside_repo": outside_repo,
                **({"source_root": authorized_root.as_posix()} if authorized_root else {}),
            })
    if requirement_source_count == 0:
        raise ValueError("至少提供一项 requirement_sources，避免脱离需求生成测试")
    if require_implementation and implementation_source_count == 0:
        raise ValueError("至少提供一项 implementation_sources，目标源码用于确定实际 API 和构造方式")
    return records


def declared_requirement_ids(records: list[dict[str, Any]]) -> set[str]:
    return {
        str(requirement_id)
        for record in records
        if record["category"] == "requirement_sources"
        for requirement_id in record.get("requirement_ids", [])
    }
