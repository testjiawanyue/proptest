"""Unit 类型生成器入口。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .java_junit5 import render as render_java
from .node_test import render as render_node
from .validator import SUPPORTED_FRAMEWORKS, validate


@dataclass(frozen=True)
class UnitGenerator:
    generation_type: str = "unit"

    def validate(self, request: dict[str, Any]) -> None:
        validate(request)

    def render(self, request: dict[str, Any]):
        framework = str(request["profile"]["framework"])
        if framework == "java-junit5":
            return render_java(request)
        if framework == "node-test":
            return render_node(request)
        raise ValueError(f"unit 暂支持：{', '.join(sorted(SUPPORTED_FRAMEWORKS))}")


GENERATOR = UnitGenerator()
