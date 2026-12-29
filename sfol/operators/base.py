"""算子抽象与执行上下文。

算子不直接持有数据，只在给定 OperatorContext 上执行纯状态转移，
便于组合、回放与单步归因。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from sfol.state import FoodState, clamp


class OperatorError(ValueError):
    """算子参数或适用条件非法。"""


@dataclass
class OperatorCall:
    """一次算子调用的不可变描述。"""

    symbol: str
    ingredients: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    phase: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OperatorCall":
        return cls(
            symbol=str(data["symbol"]),
            ingredients=list(data.get("ingredients", [])),
            params=dict(data.get("params", {})),
            phase=str(data.get("phase", "")),
        )

    def as_dict(self) -> dict[str, Any]:
        return {"symbol": self.symbol, "ingredients": list(self.ingredients), "params": dict(self.params), "phase": self.phase}


@dataclass
class OperatorContext:
    """算子执行时的可变上下文。"""

    states: dict[str, FoodState]
    targets: list[str]
    params: dict[str, Any]
    system_water: float = 0.5
    step_index: int = 0

    def target_states(self) -> list[tuple[str, FoodState]]:
        keys = self.targets if self.targets else list(self.states.keys())
        return [(k, self.states[k]) for k in keys if k in self.states]


@dataclass
class OperatorEffect:
    """算子执行摘要，写入轨迹供解释。"""

    summary: str
    applied_to: list[str]
    notes: list[str] = field(default_factory=list)


class Operator(ABC):
    """所有算子的基类：声明元数据 + 实现状态转移。"""

    symbol: str
    phase: str  # P / C / S / M
    name_zh: str
    description: str
    applicable: str = "all"  # "all" | "protein" | "vegetable" | "tofu"
    required_params: tuple[str, ...] = ()
    default_params: dict[str, Any] = {}

    def resolve_params(self, params: dict[str, Any]) -> dict[str, Any]:
        resolved = dict(self.default_params)
        resolved.update(params)
        for key in self.required_params:
            if key not in resolved:
                raise OperatorError(f"{self.symbol} 缺少必填参数：{key}")
        return resolved

    def validate_targets(self, ctx: OperatorContext) -> None:
        if not ctx.targets:
            return
        unknown = [k for k in ctx.targets if k not in ctx.states]
        if unknown:
            raise OperatorError(f"{self.symbol} 引用了未知食材：{', '.join(unknown)}")
        if self.applicable != "all":
            category_ok = {"protein": {"肉类", "水产", "蛋类"}, "vegetable": {"蔬菜", "根茎", "菌菇"}, "tofu": {"豆制品"}}
            from sfol.state import load_ingredients

            specs = load_ingredients()
            allowed = category_ok.get(self.applicable)
            if allowed is not None:
                bad = [k for k in ctx.targets if k in specs and specs[k].category not in allowed]
                if bad:
                    raise OperatorError(f"{self.symbol} 不适用于食材：{', '.join(bad)}")

    @abstractmethod
    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        """执行状态转移，原地更新 ctx.states。"""

    def __call__(self, ctx: OperatorContext) -> OperatorEffect:
        ctx.params = self.resolve_params(ctx.params)
        self.validate_targets(ctx)
        return self.apply(ctx)


def num(params: dict[str, Any], key: str, default: float = 0.0) -> float:
    """读取数值参数并校验有限性。"""
    try:
        val = float(params.get(key, default))
    except (TypeError, ValueError) as exc:
        raise OperatorError(f"参数 {key} 必须是数字") from exc
    if val != val or val in (float("inf"), float("-inf")):
        raise OperatorError(f"参数 {key} 不能为无穷或 NaN")
    return val


def positive(params: dict[str, Any], key: str, default: float, lo: float = 0.0, hi: float = 1e6) -> float:
    val = num(params, key, default)
    if val < lo or val > hi:
        raise OperatorError(f"参数 {key}={val} 超出允许区间 [{lo}, {hi}]")
    return val


def cooling_target(temp_c: float) -> float:
    """锅温对表面温度的归一比例，用于热传导估算。"""
    return clamp((temp_c - 20.0) / 200.0)
