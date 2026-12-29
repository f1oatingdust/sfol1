"""算子链执行引擎：状态轨迹采集与单步差分。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from sfol.assays import anchored_initial_state
from sfol.operators.base import OperatorCall, OperatorContext, OperatorError
from sfol.operators.registry import PHASE_ORDER, get_operator
from sfol.state import FoodState, FlavorVector, LAB, Texture, load_ingredients


@dataclass
class StepTrace:
    step: int
    symbol: str
    phase: str
    ingredients: list[str]
    params: dict[str, Any]
    summary: str
    notes: list[str] = field(default_factory=list)
    before: dict[str, dict[str, Any]] = field(default_factory=dict)
    after: dict[str, dict[str, Any]] = field(default_factory=dict)
    delta: dict[str, dict[str, float]] = field(default_factory=dict)
    system_water_before: float = 0.0
    skipped: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "symbol": self.symbol,
            "phase": self.phase,
            "ingredients": list(self.ingredients),
            "params": dict(self.params),
            "summary": self.summary,
            "notes": list(self.notes),
            "before": self.before,
            "after": self.after,
            "delta": self.delta,
            "system_water_before": round(self.system_water_before, 4),
            "skipped": self.skipped,
        }


@dataclass
class ExecutionResult:
    final_states: dict[str, FoodState]
    traces: list[StepTrace] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)

    def final_state_dict(self) -> dict[str, dict[str, Any]]:
        return {k: v.as_dict() for k, v in self.final_states.items()}


def normalize_calls(calls: Iterable[OperatorCall | dict[str, Any]]) -> list[OperatorCall]:
    return [c if isinstance(c, OperatorCall) else OperatorCall.from_dict(c) for c in calls]


def system_water(states: dict[str, FoodState]) -> float:
    """体系平均自由水：调味料（高盐渍）不参与主料自由水判定。"""
    main_keys = [k for k in states if k != "duojiao"]
    keys = main_keys or list(states.keys())
    if not keys:
        return 0.0
    return sum(states[k].water for k in keys) / len(keys)


def aggregate_states(states: dict[str, FoodState]) -> dict[str, Any]:
    """将多食材状态聚合为整道菜的感官表征。"""
    if not states:
        return {
            "color": LAB(),
            "flavor": FlavorVector(),
            "uniformity": 0.0,
            "gloss": 0.0,
            "water": 0.0,
            "done": 0.0,
            "texture": Texture(),
        }
    keys = list(states.keys())
    n = len(keys)
    color = LAB(
        sum(states[k].color.L for k in keys) / n,
        sum(states[k].color.a for k in keys) / n,
        sum(states[k].color.b for k in keys) / n,
    )
    flavor = FlavorVector()
    for dim in flavor.values:
        flavor.values[dim] = sum(states[k].flavor.get(dim) for k in keys) / n
    return {
        "color": color,
        "flavor": flavor,
        "uniformity": sum(states[k].color_uniformity for k in keys) / n,
        "gloss": sum(states[k].gloss for k in keys) / n,
        "water": system_water(states),
        "done": sum(states[k].done for k in keys) / n,
        "texture": Texture(
            sum(states[k].texture.hardness for k in keys) / n,
            sum(states[k].texture.springiness for k in keys) / n,
        ),
    }


def _state_delta(before: FoodState, after: FoodState) -> dict[str, float]:
    return {
        "done": round(after.done - before.done, 4),
        "water": round(after.water - before.water, 4),
        "maillard": round(after.flavor.get("maillard") - before.flavor.get("maillard"), 4),
        "burnt": round(after.flavor.get("burnt") - before.flavor.get("burnt"), 4),
        "gloss": round(after.gloss - before.gloss, 4),
        "uniformity": round(after.color_uniformity - before.color_uniformity, 4),
        "surface_temp": round(after.surface_temp - before.surface_temp, 2),
    }


def execute_chain(
    ingredients: Iterable[str],
    calls: Iterable[OperatorCall | dict[str, Any]],
    strict: bool = False,
    use_assays: bool = False,
) -> ExecutionResult:
    """按序执行算子链，返回终态、轨迹与执行期异常。

    strict=True 时遇算子执行错误立即抛出；默认收集违规并跳过该步，便于诊断。
    use_assays=True 时以实测/文献库水分锚定食材初始状态（v0.2）。
    """
    specs = load_ingredients()
    keys = list(ingredients)
    unknown = [k for k in keys if k not in specs]
    if unknown:
        raise ValueError(f"未知食材：{', '.join(unknown)}")
    states = {k: anchored_initial_state(k) if use_assays else specs[k].instantiate() for k in keys}
    traces: list[StepTrace] = []
    violations: list[str] = []

    for idx, call in enumerate(normalize_calls(calls), start=1):
        try:
            op = get_operator(call.symbol)
        except OperatorError as exc:
            if strict:
                raise
            violations.append(f"第 {idx} 步：{exc}")
            traces.append(
                StepTrace(idx, call.symbol, "?", list(call.ingredients), dict(call.params), str(exc), skipped=True)
            )
            continue

        before_states = {k: v.as_dict() for k, v in states.items()}
        water = system_water(states)
        ctx = OperatorContext(
            states=states,
            targets=list(call.ingredients),
            params=dict(call.params),
            system_water=water,
            step_index=idx,
        )
        try:
            effect = op(ctx)
        except (OperatorError, ValueError) as exc:
            if strict:
                raise
            violations.append(f"第 {idx} 步 {call.symbol}：{exc}")
            traces.append(
                StepTrace(idx, call.symbol, op.phase, list(call.ingredients), dict(call.params), str(exc), skipped=True)
            )
            continue

        after_states = {k: v.as_dict() for k, v in states.items()}
        snapshot_before = {k: FoodState.from_dict(before_states[k]) for k in before_states}
        delta = {k: _state_delta(snapshot_before[k], states[k]) for k in states}
        traces.append(
            StepTrace(
                step=idx,
                symbol=call.symbol,
                phase=op.phase,
                ingredients=list(call.ingredients),
                params=dict(ctx.params),
                summary=effect.summary,
                notes=effect.notes,
                before=before_states,
                after=after_states,
                delta=delta,
                system_water_before=water,
            )
        )
    return ExecutionResult(states, traces, violations)


def phase_of(symbol: str) -> str:
    try:
        return get_operator(symbol).phase
    except OperatorError:
        return "?"
