# -*- coding: utf-8 -*-
"""PR元数据读取和需求编号提取。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .common import read_json


def extract_requirement_ids(text: str, pattern: str) -> list[str]:
    """从PR标题、正文或评审内容中提取需求编号。"""
    try:
        return sorted(set(re.findall(pattern, text or "", flags=re.IGNORECASE)))
    except re.error:
        return []


def load_pr_metadata(
    *,
    pr_file: Path | None,
    pr_url: str | None,
    base_sha: str | None,
    head_sha: str | None,
) -> tuple[dict[str, Any] | None, str]:
    """读取PR元数据文件；平台URL只登记来源，不调用专有平台API。"""
    if pr_file:
        try:
            payload = read_json(pr_file)
            if not isinstance(payload, dict):
                raise ValueError("PR元数据顶层必须是对象")
            payload.setdefault("provider", "file")
            payload.setdefault("url", pr_url)
            payload.setdefault("base_sha", base_sha)
            payload.setdefault("head_sha", head_sha)
            return payload, ""
        except Exception as exc:
            return None, f"无法读取PR元数据：{exc}"
    if pr_url:
        return {
            "provider": "platform-url",
            "url": pr_url,
            "number": None,
            "title": "",
            "body": "",
            "base_sha": base_sha,
            "head_sha": head_sha,
        }, "当前平台不做在线PR元数据拉取；请提供导出的PR元数据文件和外部评审文件"
    return None, "未提供PR元数据"
