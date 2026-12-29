"""调味算子 S：向系统注入呈味物质与香气前体，并通过渗透/挂附反馈影响水分与光泽。"""

from __future__ import annotations

from typing import Any

from sfol.operators.base import Operator, OperatorContext, OperatorEffect, OperatorError, positive
from sfol.state import clamp

# 炝锅香辛料的香气/味觉贡献（v0.1 经验表）
AROMATIC_PROFILES: dict[str, dict[str, float]] = {
    "scallion": {"aromatic": 0.22, "volatile": 0.18, "sweet": 0.03},
    "garlic": {"aromatic": 0.28, "volatile": 0.22, "spicy": 0.06},
    "ginger": {"aromatic": 0.22, "volatile": 0.16, "spicy": 0.08},
    "dried_chili": {"aromatic": 0.20, "spicy": 0.34, "volatile": 0.20},
    "sichuan_pepper": {"aromatic": 0.24, "numbing": 0.36, "volatile": 0.28},
    "douban": {"aromatic": 0.20, "fermented": 0.34, "spicy": 0.26, "salty": 0.18, "umami": 0.16},
    "pickled_chili": {"fermented": 0.32, "spicy": 0.26, "sour": 0.16, "salty": 0.16},
}

# 复合味注入的基础贡献（与 ratio 叠加）
SAUCE_PROFILES: dict[str, dict[str, float]] = {
    "duojiao": {"salty": 0.26, "umami": 0.22, "spicy": 0.34, "sour": 0.12, "fermented": 0.34, "aromatic": 0.18},
    "yuxiang": {"salty": 0.18, "sweet": 0.26, "sour": 0.26, "spicy": 0.20, "fermented": 0.24, "aromatic": 0.22},
    "gongbao": {"salty": 0.18, "sweet": 0.28, "sour": 0.26, "spicy": 0.24, "numbing": 0.18, "aromatic": 0.22},
    "mala": {"salty": 0.24, "umami": 0.20, "spicy": 0.40, "numbing": 0.36, "fermented": 0.34, "aromatic": 0.20},
    "tangcu": {"sweet": 0.42, "sour": 0.38, "salty": 0.08, "aromatic": 0.12},
    "light": {"salty": 0.18, "umami": 0.10, "aromatic": 0.08},
    "soy_paste": {"salty": 0.26, "umami": 0.28, "sweet": 0.10, "fermented": 0.30, "aromatic": 0.22},
}

RATIO_DIMS: dict[str, str] = {
    "salt": "salty",
    "soy": "salty",
    "sugar": "sweet",
    "vinegar": "sour",
    "wine": "aromatic",
    "duojiao": "spicy",
    "pickled_chili": "spicy",
    "douban": "fermented",
    "chili": "spicy",
    "sichuan_pepper": "numbing",
    "sichuan_pepper_oil": "numbing",
}


class Base(Operator):
    symbol = "Base"
    phase = "S"
    name_zh = "底味"
    description = "盐/生抽/料酒打底，提供咸鲜并去腥；腌制期或下锅前"
    default_params = {"salt": 0.35, "soy": 0.15, "wine": 0.10}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        salt = positive(ctx.params, "salt", 0.35, lo=0.0, hi=2.0)
        soy = positive(ctx.params, "soy", 0.15, lo=0.0, hi=2.0)
        wine = positive(ctx.params, "wine", 0.10, lo=0.0, hi=2.0)
        for _, st in ctx.target_states():
            st.flavor.add(salty=0.32 * salt + 0.22 * soy, umami=0.18 * soy, aromatic=0.14 * wine, fishy=-0.18 * wine)
            st.water = clamp(st.water - 0.01 * salt)
        return OperatorEffect(f"底味（盐 {salt:.2f} / 生抽 {soy:.2f} / 料酒 {wine:.2f}）", [n for n, _ in ctx.target_states()])


class Aromatics(Operator):
    symbol = "Aromatics"
    phase = "S"
    name_zh = "炝锅"
    description = "油热后主料前释放脂溶性香气；温度不足则释放弱，过热则产生焦糊"
    required_params = ("kinds",)
    default_params = {"temp_c": 165.0, "duration_s": 12.0}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        kinds = ctx.params.get("kinds", [])
        if isinstance(kinds, str):
            kinds = [kinds]
        kinds = [str(k) for k in kinds]
        temp = positive(ctx.params, "temp_c", 165.0, lo=100.0, hi=240.0)
        seconds = positive(ctx.params, "duration_s", 12.0, lo=1.0, hi=120.0)
        # 脂溶性香气释放效率：140-190°C 达峰
        release = clamp((temp - 120.0) / 45.0) * clamp(seconds / 12.0)
        scorch = clamp((temp - 200.0) / 40.0) * clamp(seconds / 20.0)
        notes = []
        for kind in kinds:
            profile = AROMATIC_PROFILES.get(kind)
            if profile is None:
                notes.append(f"未知香辛料 {kind}，忽略")
                continue
            for _, st in ctx.target_states():
                st.flavor.add(**{k: v * release for k, v in profile.items()})
                st.flavor.add(burnt=0.10 * scorch)
                st.surface_oil = clamp(st.surface_oil + 0.02 * release)
        return OperatorEffect(f"炝锅（{', '.join(kinds) or '无'}）{temp:.0f}°C/{seconds:.0f}s", [n for n, _ in ctx.target_states()], notes)


class Sauce(Operator):
    symbol = "Sauce"
    phase = "S"
    name_zh = "复合味注入"
    description = "主料断生后、收汁前注入复合味型，同时带入自由水与光泽"
    required_params = ("kind",)
    default_params = {"kind": "light", "concentration": 1.0, "ratio": {}}

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        kind = str(ctx.params.get("kind", "light"))
        concentration = positive(ctx.params, "concentration", 1.0, lo=0.1, hi=3.0)
        ratio = ctx.params.get("ratio") or {}
        if not isinstance(ratio, dict):
            raise ValueError("Sauce.ratio 必须是字典")
        profile = SAUCE_PROFILES.get(kind, SAUCE_PROFILES["light"])
        # 模板偏离校验：ratio 中出现未知配比键时给出告警而非静默吞掉
        notes = []
        for key, val in ratio.items():
            if key not in RATIO_DIMS and key not in ("sugar", "soy", "salt", "vinegar"):
                notes.append(f"配比键 {key} 无量化映射，仅作标签")
        for _, st in ctx.target_states():
            deltas: dict[str, float] = {}
            for dim, strength in profile.items():
                deltas[dim] = strength * concentration * 0.55
            for key, val in ratio.items():
                dim = RATIO_DIMS.get(key)
                if dim:
                    deltas[dim] = deltas.get(dim, 0.0) + 0.30 * clamp(float(val), 0.0, 2.0) * concentration
            st.flavor.add(**deltas)
            st.water = clamp(st.water + 0.035 * concentration)
            st.gloss = clamp(st.gloss + 0.08 * concentration)
            st.color_uniformity = clamp(st.color_uniformity + 0.02 * concentration)
        return OperatorEffect(f"复合味注入（{kind}，浓度 {concentration:.2f}）", [n for n, _ in ctx.target_states()], notes)


class Finish(Operator):
    symbol = "Finish"
    phase = "S"
    name_zh = "后调"
    description = "出锅前数秒加入挥发性香气，对香通道高度敏感"
    required_params = ("kind",)
    default_params = {"kind": "scallion"}

    FINISH_PROFILES: dict[str, dict[str, float]] = {
        "scallion": {"volatile": 0.24, "aromatic": 0.16, "sweet": 0.03},
        "sesame_oil": {"volatile": 0.26, "aromatic": 0.20, "umami": 0.04},
        "sesame": {"volatile": 0.14, "aromatic": 0.16, "umami": 0.06},
        "sichuan_pepper_oil": {"volatile": 0.32, "numbing": 0.24, "aromatic": 0.18},
        "vinegar": {"volatile": 0.28, "sour": 0.18},
        "pepper": {"volatile": 0.22, "spicy": 0.10},
    }

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        kind = str(ctx.params.get("kind", "scallion"))
        profile = self.FINISH_PROFILES.get(kind, self.FINISH_PROFILES["scallion"])
        for _, st in ctx.target_states():
            st.flavor.add(**profile)
            st.gloss = clamp(st.gloss + 0.04)
            # 后调醋/香油提升回味与挂香
            st.flavor.set_max(volatile=st.flavor.get("volatile"))
        return OperatorEffect(f"后调（{kind}）", [n for n, _ in ctx.target_states()])


class Thicken(Operator):
    symbol = "Thicken"
    phase = "S"
    name_zh = "勾芡"
    description = "沸腾状态下提高粘度与风味挂附；要求体系有足够自由水"
    required_params = ("starch_pct",)
    default_params = {"starch_pct": 1.0, "temp_c": 100.0}
    MIN_WATER = 0.18

    def apply(self, ctx: OperatorContext) -> OperatorEffect:
        starch = positive(ctx.params, "starch_pct", 1.0, lo=0.1, hi=8.0)
        temp = positive(ctx.params, "temp_c", 100.0, lo=95.0, hi=130.0)
        if ctx.system_water < self.MIN_WATER:
            raise OperatorError(
                f"Thicken 无效：体系平均自由水 {ctx.system_water:.3f} < 阈值 {self.MIN_WATER}，需补液或去掉勾芡"
            )
        k = clamp(starch / 1.5)
        for _, st in ctx.target_states():
            st.flavor.scale(1.0 + 0.14 * k)
            st.gloss = clamp(st.gloss + 0.16 * k)
            st.water = clamp(st.water - 0.02 * k)
            st.color_uniformity = clamp(st.color_uniformity + 0.06 * k)
            st.surface_oil = clamp(st.surface_oil + 0.04 * k)
        return OperatorEffect(
            f"勾芡（淀粉 {starch:.1f}%、{temp:.0f}°C，挂味 +{14 * k:.0f}%）",
            [n for n, _ in ctx.target_states()],
        )


SEASONING_OPERATORS: list[type[Operator]] = [Base, Aromatics, Sauce, Finish, Thicken]
