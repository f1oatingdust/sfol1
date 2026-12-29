"""可行性剪枝：热力学兼容、水分兼容、时序偏序三条硬约束。

任一违反即剔除候选；返回可读的违规原因供定向修复。
"""

from __future__ import annotations

from typing import Any, Iterable

from sfol.engine import execute_chain, normalize_calls, phase_of, system_water
from sfol.operators.registry import get_operator
from sfol.operators.seasoning import Thicken
from sfol.state import load_ingredients, load_templates


def check_constraints(
    ingredients: Iterable[str],
    calls: Iterable[OperatorCall | dict[str, Any]],
    template_key: str,
    use_assays: bool = False,
) -> list[str]:
    """返回违反的硬约束列表；空列表表示通过。"""
    violations: list[str] = []
    keys = list(ingredients)
    chain = normalize_calls(calls)
    specs = load_ingredients()
    templates = load_templates()

    unknown_ing = [k for k in keys if k not in specs]
    if unknown_ing:
        violations.append(f"未知食材：{', '.join(unknown_ing)}")
    if template_key not in templates:
        violations.append(f"未知味型模板：{template_key}")
        return violations
    template = templates[template_key]

    symbols = [c.symbol for c in chain]
    for idx, sym in enumerate(symbols, start=1):
        try:
            get_operator(sym)
        except Exception as exc:
            violations.append(f"第 {idx} 步 {sym} 非法：{exc}")
        if chain[idx - 1].ingredients:
            bad = [k for k in chain[idx - 1].ingredients if k not in specs]
            if bad:
                violations.append(f"第 {idx} 步 {sym} 引用未知食材：{', '.join(bad)}")
    if violations:
        return violations

    for call in chain:
        for key in call.ingredients or keys:
            spec = specs[key]
            if spec.form != "solid" and call.symbol in ("Dice", "Slice"):
                violations.append(f"形态冲突：{spec.name_zh} 默认不使用 {call.symbol}，建议{spec.prep_hint}")
            if spec.form == "liquid" and call.symbol in ("Blanch", "Dust", "Coat", "DoubleFry"):
                violations.append(f"形态冲突：液态的{spec.name_zh}不适用 {call.symbol}")

    # 1. 热力学兼容
    if template.maillard_target > 0.55 and "StirFry_slide" in symbols:
        violations.append(
            f"热力学冲突：目标味型「{template.name_zh}」要求焦香 {template.maillard_target:.2f} > 0.55，"
            "StirFry_slide（中温上浆、低美拉德）不能满足，需切换为 StirFry_high 或 PanFry"
        )
    if template.maillard_target < 0.25 and any(s in symbols for s in ("StirFry_dry", "DoubleFry")):
        violations.append(
            f"热力学冲突：目标味型「{template.name_zh}」偏清鲜（焦香目标 {template.maillard_target:.2f}），"
            "StirFry_dry / DoubleFry 会造成过度脱水与焦化"
        )

    # 2. 水分兼容：模拟至 Thicken 之前，检查体系自由水
    for idx, call in enumerate(chain):
        if call.symbol == "Thicken":
            prefix = execute_chain(keys, chain[:idx], strict=False, use_assays=use_assays)
            water = system_water(prefix.final_states)
            if water < Thicken.MIN_WATER:
                violations.append(
                    f"水分冲突：第 {idx + 1} 步 Thicken 前体系平均自由水 {water:.3f} < 阈值 {Thicken.MIN_WATER}，需补液或去掉勾芡"
                )
            if not any(c.symbol in ("Sauce", "Base", "Blanch") for c in chain[:idx]):
                violations.append("水分冲突：Thicken 前缺少带液算子（Sauce/Base/Blanch），无法形成芡汁")

    # 3. 时序偏序
    first = {sym: next((i for i, s in enumerate(symbols) if s == sym), None) for sym in set(symbols)}
    positions = {sym: [i for i, s in enumerate(symbols) if s == sym] for sym in set(symbols)}
    c_indices = [i for i, c in enumerate(chain) if phase_of(c.symbol) == "C"]
    s_indices = [i for i, c in enumerate(chain) if phase_of(c.symbol) == "S"]
    m_indices = [i for i, c in enumerate(chain) if phase_of(c.symbol) == "M"]

    if first.get("Base") is not None and first.get("Aromatics") is not None and first["Base"] > first["Aromatics"]:
        violations.append("时序违规：Base（底味）必须早于 Aromatics（炝锅）")
    if first.get("Aromatics") is not None and c_indices and max(positions["Aromatics"]) > min(c_indices):
        violations.append("时序违规：Aromatics（炝锅）必须在主料下锅之前")
    if c_indices and first.get("Sauce") is not None and max(c_indices) > first["Sauce"]:
        violations.append("时序违规：所有 C 热加工算子必须早于 Sauce（复合味注入）")
    if first.get("Thicken") is not None and first.get("Sauce") is not None and first["Sauce"] > first["Thicken"]:
        violations.append("时序违规：Sauce 必须早于 Thicken（勾芡）")
    if first.get("Finish") is not None and first.get("Thicken") is not None and first["Thicken"] > first["Finish"]:
        violations.append("时序违规：Thicken 必须早于 Finish（后调）")
    if m_indices and (c_indices or s_indices) and min(m_indices) < max(c_indices + s_indices):
        violations.append("时序违规：M 修饰算子必须位于链尾（所有 C/S 算子之后）")
    if first.get("Finish") is not None and m_indices and first["Finish"] > min(m_indices):
        violations.append("时序违规：Finish（出锅前）应早于 M 修饰算子")

    # P 算子必须早于对应食材的 C 算子
    for key in keys:
        p_idx = [i for i, c in enumerate(chain) if phase_of(c.symbol) == "P" and key in c.ingredients]
        c_idx = [i for i, c in enumerate(chain) if phase_of(c.symbol) == "C" and key in c.ingredients]
        if p_idx and c_idx and max(p_idx) > min(c_idx):
            violations.append(f"时序违规：食材 {key} 的预处理算子必须早于其热加工算子")

    return violations


def is_feasible(
    ingredients: Iterable[str],
    calls: Iterable[OperatorCall | dict[str, Any]],
    template_key: str,
    use_assays: bool = False,
) -> bool:
    return not check_constraints(ingredients, calls, template_key, use_assays=use_assays)
