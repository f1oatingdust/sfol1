"""算子唯一注册表：符号 → 算子实例。"""

from __future__ import annotations

from typing import Any

from sfol.operators.base import Operator, OperatorError
from sfol.operators.finish import FINISH_OPERATORS
from sfol.operators.preprocess import PRE_OPERATORS
from sfol.operators.seasoning import SEASONING_OPERATORS
from sfol.operators.thermal import THERMAL_OPERATORS

PHASE_ORDER = {"P": 0, "C": 1, "S": 2, "M": 3}

_ALL_CLASSES = PRE_OPERATORS + THERMAL_OPERATORS + SEASONING_OPERATORS + FINISH_OPERATORS
REGISTRY: dict[str, Operator] = {cls.symbol: cls() for cls in _ALL_CLASSES}


def get_operator(symbol: str) -> Operator:
    try:
        return REGISTRY[symbol]
    except KeyError as exc:
        raise OperatorError(f"未知算子：{symbol}") from exc


def list_operators(phase: str | None = None) -> list[Operator]:
    ops = list(REGISTRY.values())
    if phase is not None:
        if phase not in PHASE_ORDER:
            raise OperatorError(f"未知算子类别：{phase}")
        ops = [op for op in ops if op.phase == phase]
    return sorted(ops, key=lambda op: (PHASE_ORDER[op.phase], op.symbol))


def operator_catalog() -> list[dict[str, Any]]:
    return [
        {
            "symbol": op.symbol,
            "phase": op.phase,
            "name_zh": op.name_zh,
            "description": op.description,
            "applicable": op.applicable,
            "required_params": list(op.required_params),
            "default_params": dict(op.default_params),
        }
        for op in list_operators()
    ]
