"""F4 外部测试结果解析适配器。"""

from .junit_adapter import parse_junit
from .node_test_adapter import parse_node_test

__all__ = ["parse_junit", "parse_node_test"]
