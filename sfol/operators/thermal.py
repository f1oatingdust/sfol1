"""热加工算子 C：美拉德、焦化、脱水、蛋白质变性的非线性动力学。

速率常数由 sfol.calibration 的活动 profile 提供（默认 v0.1_baseline 与 v0.1 完全一致，
可通过观测拟合或切换 profile 替换）：温度每 +10°C 美拉德速率约翻倍，
热传导时间 ∝ thickness²（由 P 算子厚度进入分母实现 P/C 强耦合），
并通过自由水的蒸发潜热冷却区分油温与表面有效温度。
"""

from __future__ import annotations

import math
from typing import Any

from sfol.calibration import active_profile
from sfol.operators.base import Operator, OperatorContext, OperatorEffect, OperatorError, positive
from sfol.state import FoodState, clamp

DT_S = 0.25  # 默认固定积分步长（秒），实际以活动 profile 的 dt_s 为准


def integrate_thermal(
    st: FoodState,
    temp_c: float,
    duration_s: float,
    mode: str,
    toss_hz: float = 1.0,
    contact: str = "bottom",
    time_factor: float = 1.,
    phase_oil: float | None = None,
) -> dict[str, float]:
    """以固定步长积分单食材的热状态轨迹，返回本次累计变化量。"""
    cal = active_profile()
    data = cal.data
    f = data["modes"][mode]
    th, dm_par, ma_par, wt_par, bu_par = (
        data["thermal"], data["done"], data["maillard"], data["water"], data["burnt"]
    )
    thickness_factor = clamp(
        (max(st.thickness_mm, 1.0) / float(th["thickness_ref_mm"])) ** float(th["thickness_exponent"]),
        float(th["thickness_factor_lo"]),
        float(th["thickness_factor_hi"]),
    )
    if not isinstance(time_factor, (int, float)) or not .4 <= time_factor <= 4:
        raise OperatorError("热加工时间系数越界")
    thickness_factor *= time_factor
    steps = max(1, int(math.ceil(duration_s / cal.dt_s)))
    dt = duration_s / steps
    toss_relief = clamp(toss_hz / 2.0, 0.0, 1.0)
    contact_penalty = float(th["contact_pan_penalty"]) if (mode == "pan" and contact == "bottom") else 1.0
    oil_shield = 1.0 - float(th["oil_shield_coeff"]) * (st.surface_oil if phase_oil is None else phase_oil)

    before = (st.done, st.water, st.flavor.get("maillard"), st.flavor.get("burnt"))

    for _ in range(steps):
        # 有效受热进度：厚切降低单位时间内的热渗透速率（T_cook ∝ thickness²）
        p = dt / thickness_factor
        # 蒸发潜热冷却：油温与食材表面有效温度之差随自由水增大
        surf_temp = temp_c - float(th["cooling_coeff"]) * st.water * (
            1.0 - float(th["oil_cooling_relief"]) * st.surface_oil
        )

        k_maillard = float(ma_par["k0"]) * (float(ma_par["q10"]) ** ((surf_temp - float(ma_par["ref_c"])) / 10.0)) * f["maillard"] * oil_shield
        k_done = f["done_k"] * (2.0 ** ((temp_c - float(f["done_ref"])) / float(dm_par["ref_c_span"]))) * (1.0 - float(dm_par["water_relief"]) * st.water)
        k_water = float(wt_par["k0"]) * max(0.0, (temp_c - float(wt_par["ref_c"])) / float(wt_par["span_c"])) * f["water"] * oil_shield
        k_burnt = float(bu_par["k0"]) * (float(bu_par["q10"]) ** ((surf_temp - float(bu_par["ref_c"])) / 10.0)) * f["burnt"] * contact_penalty

        d_maillard = k_maillard * p * (1.0 - 0.45 * st.done)
        dd = k_done * p * (1.0 - float(dm_par["saturation"]) * st.done)
        dw = k_water * p * (float(wt_par["base_ratio"]) + (1.0 - float(wt_par["base_ratio"])) * st.water)
        db = k_burnt * p * (1.0 + 2.0 * max(0.0, st.done - 0.85))

        st.done = clamp(st.done + dd)
        st.water = clamp(st.water - dw)
        st.surface_temp = max(st.surface_temp, surf_temp)
        st.flavor.add(maillard=d_maillard, aromatic=0.35 * d_maillard + 0.0005 * p, burnt=db)
        st.flavor.set_max(volatile=clamp(0.10 + 0.65 * d_maillard + 0.25 * (1.0 - toss_relief) * d_maillard))

        # 色泽：美拉德褐变（L↓ a↑ b↑），过熟发黑
        st.color.L = clamp(st.color.L - 24.0 * d_maillard - 28.0 * db, 5.0, 100.0)
        st.color.a = clamp(st.color.a + 16.0 * d_maillard - 6.0 * db, -60.0, 60.0)
        st.color.b = clamp(st.color.b + 20.0 * d_maillard - 8.0 * db, -60.0, 60.0)

        # 质构：脱水与高温硬化；滑炒保水增弹
        st.texture.hardness = clamp(st.texture.hardness + 0.004 * p * f["harden"] * (1.0 + 0.5 * (1.0 - st.water)))
        st.texture.springiness = clamp(
            st.texture.springiness + (-0.002 * max(0.0, f["harden"]) + 0.002 * max(0.0, -f["harden"])) * p
        )

        # 均匀度：翻动不足或单面煎制拉低均匀度
        uneven = (0.0010 * (1.0 - toss_relief) * f["maillard"] + (0.0022 if mode == "pan" else 0.0)) * p
        st.color_uniformity = clamp(st.color_uniformity - uneven)
        st.gloss = clamp(st.gloss + 0.0008 * p * (1.0 if mode in ("high", "pan", "fry2") else 0.0) - 0.0012 * p * (1.0 if mode == "dry" else 0.0))
        st.surface_oil = clamp(st.surface_oil + (0.0009 if mode in ("high", "pan", "fry2") else 0.0) * p)

    return {
        "done": round(st.done - before[0], 4),
        "water": round(st.water - before[1], 4),
        "maillard": round(st.flavor.get("maillard") - before[2], 4),
        "burnt": round(st.flavor.get("burnt") - before[3], 4),
        "thickness_factor": round(thickness_factor, 3),
    }


def _factor(ctx, key):
    factors = ctx.params.get("time_factors", {})
    if not isinstance(factors, dict):
        raise OperatorError("time_factors 应为食材系数表")
    return factors.get(key, 1.)


class ThermalOperator(Operator):
    phase = "C"
    mode: str = "high"

    def _run(self, ctx: OperatorContext, temp_c: float, duration_s: float, **kwargs: Any) -> OperatorEffect:
        notes = []
        for name, st in ctx.target_states():
            d = integrate_thermal(st, temp_c, duration_s, self.mode, time_factor=_factor(ctx, name), **kwargs)
            notes.append(f"{name}: Δ熟度 {d['done']:+.2f}, Δ水分 {d['water']:+.2f}, 厚度因子 {d['thickness_factor']:.2f}")
        return OperatorEffect(
            f"{self.name_zh} {temp_c:.0f}°C / {duration_s:.0f}s",
            [n for n, _ in ctx.target_states()],
            notes,
        )


class StirFry_high(ThermalOperator):
    symbol = "StirFry_high"
    name_zh = "爆炒"
    description = "高温油介质，美拉德 + 快速蒸发，维持脆感"
    mode = "high"
    required_params = ("temp_c", "duration_s")
    default_params = {"temp_c": 190.0, "duration_s": 45.0, "toss_hz": 1.5}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        return self._run(
            ctx,
            positive(ctx.params, "temp_c", 190.0, lo=120.0, hi=260.0),
            positive(ctx.params, "duration_s", 45.0, lo=1.0, hi=900.0),
            toss_hz=positive(ctx.params, "toss_hz", 1.5, lo=0.0, hi=6.0),
        )


class StirFry_slide(ThermalOperator):
    symbol = "StirFry_slide"
    name_zh = "滑炒"
    description = "中温上浆，蛋白质凝固、低美拉德、高保水滑嫩"
    mode = "slide"
    required_params = ("temp_c", "duration_s")
    default_params = {"temp_c": 150.0, "duration_s": 60.0, "toss_hz": 1.2}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        return self._run(
            ctx,
            positive(ctx.params, "temp_c", 150.0, lo=90.0, hi=190.0),
            positive(ctx.params, "duration_s", 60.0, lo=1.0, hi=900.0),
            toss_hz=positive(ctx.params, "toss_hz", 1.2, lo=0.0, hi=6.0),
        )


class StirFry_dry(ThermalOperator):
    symbol = "StirFry_dry"
    name_zh = "煸炒"
    description = "少油/干锅，脱水为主，轻度焦化，质构变韧/干香"
    mode = "dry"
    required_params = ("temp_c", "duration_s")
    default_params = {"temp_c": 175.0, "duration_s": 120.0, "toss_hz": 0.8}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        return self._run(
            ctx,
            positive(ctx.params, "temp_c", 175.0, lo=100.0, hi=240.0),
            positive(ctx.params, "duration_s", 120.0, lo=1.0, hi=900.0),
            toss_hz=positive(ctx.params, "toss_hz", 0.8, lo=0.0, hi=6.0),
        )


class PanFry(ThermalOperator):
    symbol = "PanFry"
    name_zh = "煎"
    description = "单面接触局部美拉德，表面焦化、均匀度下降"
    mode = "pan"
    required_params = ("temp_c", "duration_s")
    default_params = {"temp_c": 180.0, "duration_s": 120.0, "contact": "bottom"}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        return self._run(
            ctx,
            positive(ctx.params, "temp_c", 180.0, lo=110.0, hi=250.0),
            positive(ctx.params, "duration_s", 120.0, lo=1.0, hi=900.0),
            contact=str(ctx.params.get("contact", "bottom")),
        )


class DoubleFry(ThermalOperator):
    symbol = "DoubleFry"
    name_zh = "复炸"
    description = "两段油温：先熟化后脆化，外壳脆内部多汁"
    mode = "fry1"
    required_params = ("t1_c", "t1_s", "t2_c", "t2_s")
    default_params = {"t1_c": 165.0, "t1_s": 90.0, "t2_c": 195.0, "t2_s": 35.0}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        t1_c = positive(ctx.params, "t1_c", 165.0, lo=110.0, hi=220.0)
        t1_s = positive(ctx.params, "t1_s", 90.0, lo=1.0, hi=600.0)
        t2_c = positive(ctx.params, "t2_c", 195.0, lo=150.0, hi=260.0)
        t2_s = positive(ctx.params, "t2_s", 35.0, lo=1.0, hi=300.0)
        if t2_c <= t1_c:
            raise OperatorError("DoubleFry 第二段油温必须高于第一段")
        notes = []
        for name, st in ctx.target_states():
            d1 = integrate_thermal(st, t1_c, t1_s, "fry1", time_factor=_factor(ctx, name), toss_hz=1.2)
            d2 = integrate_thermal(st, t2_c, t2_s, "fry2", time_factor=_factor(ctx, name), toss_hz=1.5)
            st.texture.hardness = clamp(st.texture.hardness + 0.14)
            st.texture.springiness = clamp(st.texture.springiness - 0.06)
            st.gloss = clamp(st.gloss + 0.10)
            notes.append(f"{name}: 一段 Δd {d1['done']:+.2f}，二段 Δw {d2['water']:+.2f}")
        return OperatorEffect(
            f"复炸 {t1_c:.0f}°C/{t1_s:.0f}s + {t2_c:.0f}°C/{t2_s:.0f}s",
            [n for n, _ in ctx.target_states()],
            notes,
        )


THERMAL_OPERATORS: list[type[Operator]] = [
    StirFry_high,
    StirFry_slide,
    StirFry_dry,
    PanFry,
    DoubleFry,
]
