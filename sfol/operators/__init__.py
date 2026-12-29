"""SFOL 算子库：P 预处理 / C 热加工 / S 调味 / M 修饰。"""

from sfol.operators.base import Operator, OperatorCall, OperatorContext, OperatorEffect, OperatorError
from sfol.operators.registry import PHASE_ORDER, REGISTRY, get_operator, list_operators, operator_catalog

__all__ = [
    "Operator",
    "OperatorCall",
    "OperatorContext",
    "OperatorEffect",
    "OperatorError",
    "PHASE_ORDER",
    "REGISTRY",
    "get_operator",
    "list_operators",
    "operator_catalog",
]
