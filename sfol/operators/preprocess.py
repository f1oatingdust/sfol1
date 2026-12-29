"""预处理算子 P：改变初始状态，不产生热化学反应。"""

from __future__ import annotations

from typing import Any

from sfol.operators.base import Operator, OperatorContext, OperatorEffect, num, positive
from sfol.state import clamp


class Slice(Operator):
    symbol = "Slice"
    phase = "P"
    name_zh = "切片"
    description = "减小特征尺寸、增大比表面积，后续热传导时间近似 ∝ thickness²"
    required_params = ("thickness_mm",)
    default_params = {"thickness_mm": 5.0}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        thickness = positive(ctx.params, "thickness_mm", 5.0, lo=0.5, hi=60.0)
        notes = []
        for name, st in ctx.target_states():
            old = st.thickness_mm
            st.thickness_mm = thickness
            # 切面暴露带来少量自由水损失；薄切失水更多
            exposure = clamp((old - thickness) / max(old, 1.0), 0.0, 1.0)
            st.water = clamp(st.water - 0.015 * exposure, 0.0, 1.0)
            st.color_uniformity = clamp(st.color_uniformity - 0.01 * exposure, 0.0, 1.0)
            notes.append(f"{name}: {old:.1f}mm → {thickness:.1f}mm，热传导时长因子 {(thickness / 8.0) ** 2:.2f}")
        return OperatorEffect(f"切片至 {thickness:.1f}mm", [n for n, _ in ctx.target_states()], notes)


class Dice(Operator):
    symbol = "Dice"
    phase = "P"
    name_zh = "切丁/切碎"
    description = "减小特征尺寸并改变入口颗粒感"
    required_params = ("size_mm",)
    default_params = {"size_mm": 10.0}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        size = positive(ctx.params, "size_mm", 10.0, lo=1.0, hi=60.0)
        for _, st in ctx.target_states():
            st.thickness_mm = size
            st.water = clamp(st.water - 0.018, 0.0, 1.0)
            st.texture.hardness = clamp(st.texture.hardness + 0.03)
            st.texture.springiness = clamp(st.texture.springiness - 0.02)
        return OperatorEffect(f"切丁/切碎至 {size:.1f}mm", [n for n, _ in ctx.target_states()])


class Marinate(Operator):
    symbol = "Marinate"
    phase = "P"
    name_zh = "腌制"
    description = "渗透压部分脱水 + 盐溶蛋白保水 + 蛋白酶嫩化，注入底味"
    required_params = ("salt_pct", "starch_pct", "time_min")
    default_params = {"salt_pct": 0.8, "starch_pct": 2.0, "time_min": 5.0, "tenderizer": False}
    applicable = "protein"

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        salt = positive(ctx.params, "salt_pct", 0.8, lo=0.0, hi=10.0)
        starch = positive(ctx.params, "starch_pct", 2.0, lo=0.0, hi=15.0)
        minutes = positive(ctx.params, "time_min", 5.0, lo=0.0, hi=240.0)
        tenderizer = bool(ctx.params.get("tenderizer", False))
        t = clamp(minutes / 15.0)
        for _, st in ctx.target_states():
            # 盐溶蛋白保水抵消一部分渗透脱水；高盐则净脱水
            dehydration = clamp(0.055 * t * max(0.0, salt - 0.4) - 0.020 * t * min(salt, 1.5))
            st.water = clamp(st.water - dehydration + 0.012 * t * (starch / 3.0))
            if tenderizer:
                st.texture.hardness = clamp(st.texture.hardness - 0.16 * t)
                st.texture.springiness = clamp(st.texture.springiness + 0.05 * t)
            st.flavor.add(salty=clamp(0.18 * salt * t), umami=0.06 * t)
            st.surface_oil = clamp(st.surface_oil + 0.04 * t)
            st.gloss = clamp(st.gloss + 0.03 * t)
        return OperatorEffect(
            f"腌制 {minutes:.0f}min（盐 {salt:.1f}%、淀粉 {starch:.1f}%）",
            [n for n, _ in ctx.target_states()],
        )


class Blanch(Operator):
    symbol = "Blanch"
    phase = "P"
    name_zh = "焯水"
    description = "灭酶护色、去除异味与部分苦味、预熟化"
    required_params = ("temp_c", "duration_s")
    default_params = {"temp_c": 96.0, "duration_s": 30.0}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        temp = positive(ctx.params, "temp_c", 96.0, lo=60.0, hi=100.0)
        seconds = positive(ctx.params, "duration_s", 30.0, lo=1.0, hi=600.0)
        intensity = clamp((temp - 70.0) / 30.0) * clamp(seconds / 60.0)
        notes = []
        for name, st in ctx.target_states():
            st.done = clamp(st.done + 0.22 * intensity)
            st.water = clamp(st.water + 0.03 * intensity)
            st.surface_temp = max(st.surface_temp, temp)
            # 灭酶护色：亮度略升、绿色更鲜明（a 更负）
            st.color.L = clamp(st.color.L + 2.5 * intensity, 0.0, 100.0)
            st.color.a = clamp(st.color.a - 2.0 * intensity, -60.0, 60.0)
            st.flavor.add(fishy=-0.12 * intensity, bitter=-0.28 * intensity * clamp(st.flavor.get("bitter")))
            st.texture.springiness = clamp(st.texture.springiness + 0.03 * intensity)
            st.color_uniformity = clamp(st.color_uniformity + 0.03 * intensity)
            if st.flavor.get("bitter") > 0.3:
                notes.append(f"{name}: 苦味强度由 {st.flavor.get('bitter'):.2f} 降低")
        return OperatorEffect(f"焯水 {temp:.0f}°C / {seconds:.0f}s", [n for n, _ in ctx.target_states()], notes)


class Coat(Operator):
    symbol = "Coat"
    phase = "P"
    name_zh = "上浆/挂糊"
    description = "表面形成保护层，锁水并影响滑/脆口感"
    required_params = ("starch_pct",)
    default_params = {"starch_pct": 2.0, "egg": False, "oil": True}
    applicable = "protein"

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        starch = positive(ctx.params, "starch_pct", 2.0, lo=0.0, hi=20.0)
        egg = bool(ctx.params.get("egg", False))
        oil = bool(ctx.params.get("oil", True))
        for _, st in ctx.target_states():
            st.surface_oil = clamp(st.surface_oil + (0.18 if oil else 0.06))
            st.gloss = clamp(st.gloss + 0.10 + 0.06 * (1 if egg else 0))
            st.water = clamp(st.water + 0.02 * clamp(starch / 4.0))
            if egg:
                st.color.b = clamp(st.color.b + 3.0, -60.0, 60.0)
            st.texture.springiness = clamp(st.texture.springiness + 0.04)
        return OperatorEffect(
            f"上浆（淀粉 {starch:.1f}%、蛋液 {'有' if egg else '无'}）",
            [n for n, _ in ctx.target_states()],
        )


class Dust(Operator):
    symbol = "Dust"
    phase = "P"
    name_zh = "拍粉"
    description = "表面干燥，促进后续美拉德与焦化"
    required_params = ("starch_pct",)
    default_params = {"starch_pct": 4.0}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        starch = positive(ctx.params, "starch_pct", 4.0, lo=0.0, hi=25.0)
        for _, st in ctx.target_states():
            st.water = clamp(st.water - 0.06 * clamp(starch / 8.0))
            st.gloss = clamp(st.gloss - 0.05)
            st.color_uniformity = clamp(st.color_uniformity - 0.02)
            st.texture.hardness = clamp(st.texture.hardness + 0.02)
        return OperatorEffect(f"拍粉 {starch:.1f}%", [n for n, _ in ctx.target_states()])


class Beat(Operator):
    symbol = "Beat"
    phase = "P"
    name_zh = "打散"
    description = "打散蛋液等液态食材，提高受热均匀度"
    required_params = ("duration_s",)
    default_params = {"duration_s": 20.0}
    applicable = "protein"

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        seconds = positive(ctx.params, "duration_s", 20.0, lo=1.0, hi=300.0)
        k = clamp(seconds / 30.0)
        for _, st in ctx.target_states():
            st.color_uniformity = clamp(st.color_uniformity + 0.06 * k)
            st.texture.springiness = clamp(st.texture.springiness + 0.04 * k)
            st.gloss = clamp(st.gloss + 0.04 * k)
        return OperatorEffect(f"打散 {seconds:.0f}s", [n for n, _ in ctx.target_states()])


PRE_OPERATORS: list[type[Operator]] = [Slice, Dice, Marinate, Blanch, Coat, Dust, Beat]
