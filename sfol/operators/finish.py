"""修饰算子 M：出锅前后的非热变化。"""

from __future__ import annotations

from sfol.operators.base import Operator, OperatorContext, OperatorEffect, positive
from sfol.state import clamp


class OilFinish(Operator):
    symbol = "OilFinish"
    phase = "M"
    name_zh = "淋明油"
    description = "提升光泽度与脂溶性香气"
    default_params = {"oil_type": "sesame", "amount": 0.15}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        amount = positive(ctx.params, "amount", 0.15, lo=0.0, hi=1.0)
        oil_type = str(ctx.params.get("oil_type", "sesame"))
        num_aroma = {"sesame": 0.20, "chili": 0.14, "sichuan_pepper": 0.22}.get(oil_type, 0.14)
        for _, st in ctx.target_states():
            st.gloss = clamp(st.gloss + 0.24 * clamp(amount / 0.2))
            st.surface_oil = clamp(st.surface_oil + 0.22 * clamp(amount / 0.2))
            st.flavor.add(aromatic=num_aroma * clamp(amount / 0.2), volatile=0.08 * clamp(amount / 0.2))
            if oil_type == "chili":
                st.flavor.add(spicy=0.10)
            if oil_type == "sichuan_pepper":
                st.flavor.add(numbing=0.14)
        return OperatorEffect(f"淋明油（{oil_type}，{amount:.2f}）", [n for n, _ in ctx.target_states()])


class DustFinish(Operator):
    symbol = "DustFinish"
    phase = "M"
    name_zh = "撒粉"
    description = "表面香气浓度与视觉颗粒感提升"
    required_params = ("kind",)
    default_params = {"kind": "sesame"}

    PROFILES = {
        "sesame": {"aromatic": 0.18, "volatile": 0.10, "umami": 0.04},
        "sichuan_pepper": {"numbing": 0.24, "aromatic": 0.14, "volatile": 0.18},
        "cumin": {"aromatic": 0.26, "volatile": 0.20},
        "peanut": {"aromatic": 0.16, "umami": 0.08},
    }

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        kind = str(ctx.params.get("kind", "sesame"))
        profile = self.PROFILES.get(kind, self.PROFILES["sesame"])
        for _, st in ctx.target_states():
            st.flavor.add(**profile)
            st.color_uniformity = clamp(st.color_uniformity - 0.03)
            st.gloss = clamp(st.gloss - 0.03)
        return OperatorEffect(f"撒粉（{kind}）", [n for n, _ in ctx.target_states()])


class Plate(Operator):
    symbol = "Plate"
    phase = "M"
    name_zh = "拼盘/垫底"
    description = "吸收多余汁液，影响色泽对比与均匀度"
    required_params = ("base",)
    default_params = {"base": "lettuce"}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        base = str(ctx.params.get("base", "lettuce"))
        for _, st in ctx.target_states():
            st.water = clamp(st.water - 0.02)
            st.gloss = clamp(st.gloss - 0.02)
            st.color_uniformity = clamp(st.color_uniformity + 0.02)
        return OperatorEffect(f"拼盘/垫底（{base}）", [n for n, _ in ctx.target_states()])


FINISH_OPERATORS: list[type[Operator]] = [OilFinish, DustFinish, Plate]
