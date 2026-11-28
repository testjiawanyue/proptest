"""测试类型注册表。"""
from __future__ import annotations

from generators.unit import GENERATOR as UNIT_GENERATOR
from generators.contract import GENERATOR as CONTRACT_GENERATOR
from generators.integration import GENERATOR as INTEGRATION_GENERATOR
from generators.e2e import GENERATOR as E2E_GENERATOR
from generators.resilience import GENERATOR as RESILIENCE_GENERATOR


GENERATION_TYPES = ("unit", "contract", "integration", "e2e", "resilience")
_GENERATORS = {
    "unit": UNIT_GENERATOR,
    "contract": CONTRACT_GENERATOR,
    "integration": INTEGRATION_GENERATOR,
    "e2e": E2E_GENERATOR,
    "resilience": RESILIENCE_GENERATOR,
}


def generator_for(generation_type: str):
    """按类型返回生成器。"""
    if generation_type not in GENERATION_TYPES:
        raise ValueError(f"未知测试生成类型：{generation_type}")
    generator = _GENERATORS.get(generation_type)
    return generator
