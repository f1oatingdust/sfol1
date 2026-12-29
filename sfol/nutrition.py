"""个体化权重与低钠/低脂营养约束（v0.2）。

营养估算基于食材实测/文献库（sfol.assays）与算子调用中的调料/用油参数；
饮食预设与自定义上限可同时驱动评分权重、软性扣分与生成剪枝。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from sfol.assays import load_assays
from sfol.engine import normalize_calls
from sfol.entity import FoodEntity
from sfol.operators.preprocess import Marinate
from sfol.state import clamp, load_templates

DIET_PRESETS: dict[str, dict[str, Any]] = {
    # 非目标维度使用宽松上限，确保 low_sodium 仅约束钠、low_fat 仅约束脂肪
    "balanced": {"name_zh": "均衡", "sodium_limit_mg": 1800.0, "fat_limit_g": 30.0, "calorie_limit_kcal": 900.0},
    "low_sodium": {"name_zh": "低钠", "sodium_limit_mg": 600.0, "fat_limit_g": 60.0, "calorie_limit_kcal": 2000.0},
    "low_fat": {"name_zh": "低脂", "sodium_limit_mg": 3000.0, "fat_limit_g": 16.0, "calorie_limit_kcal": 2000.0},
    "low_sodium_low_fat": {"name_zh": "低钠低脂", "sodium_limit_mg": 600.0, "fat_limit_g": 16.0, "calorie_limit_kcal": 2000.0},
}

SODIUM_PER_G = {
    "salt": 393.0,
    "soy": 58.0,
    "duojiao": 26.0,
    "pickled_chili": 22.0,
    "douban": 45.0,
}

COOKING_OIL_G = {
    "StirFry_high": 10.0,
    "StirFry_slide": 8.0,
    "StirFry_dry": 2.0,
    "PanFry": 6.0,
    "DoubleFry": 20.0,
}
DIET_OIL_SCALE = {"balanced": 1.0, "low_sodium": 1.0, "low_fat": 0.5, "low_sodium_low_fat": 0.5}


@dataclass(frozen=True)
class NutritionProfile:
    diet: str = "balanced"
    sodium_limit_mg: float | None = None
    fat_limit_g: float | None = None
    calorie_limit_kcal: float | None = None
    weights: tuple[float, float, float] | None = None
    emphasize: tuple[str, ...] = ()
    deemphasize: tuple[str, ...] = ()
    strict_nutrition: bool = False
    cooking_oil_scale: float | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any] | "NutritionProfile" | None) -> "NutritionProfile":
        if data is None or isinstance(data, cls):
            return data or cls()
        if not isinstance(data, dict):
            raise ValueError("profile 必须是对象")
        diet = str(data.get("diet", "balanced"))
        if diet not in DIET_PRESETS:
            raise ValueError(f"未知饮食模式：{diet}")
        limits = {}
        for key, label in (("sodium_limit_mg", "钠上限"), ("fat_limit_g", "脂肪上限"), ("calorie_limit_kcal", "热量上限")):
            val = data.get(key)
            if val is not None:
                try:
                    val = float(val)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"{label} 必须是数字") from exc
                if val <= 0:
                    raise ValueError(f"{label} 必须大于 0")
                limits[key] = val
            else:
                limits[key] = None
        weights = data.get("weights")
        if weights is not None:
            try:
                weights = tuple(float(x) for x in weights)
            except (TypeError, ValueError) as exc:
                raise ValueError("weights 必须是三个数字") from exc
            if len(weights) != 3 or any(x < 0 for x in weights) or sum(weights) <= 0:
                raise ValueError("weights 必须是三个非负数字且总和大于 0")
        channels = {"color", "aroma", "taste"}
        emphasize = tuple(str(x) for x in (data.get("emphasize") or ()))
        deemphasize = tuple(str(x) for x in (data.get("deemphasize") or ()))
        bad = (set(emphasize) | set(deemphasize)) - channels
        if bad:
            raise ValueError(f"偏好通道非法：{', '.join(sorted(bad))}")
        oil_scale = data.get("cooking_oil_scale")
        if oil_scale is not None:
            try:
                oil_scale = float(oil_scale)
            except (TypeError, ValueError) as exc:
                raise ValueError("cooking_oil_scale 必须是数字") from exc
            if oil_scale <= 0 or oil_scale > 2:
                raise ValueError("cooking_oil_scale 必须在 (0, 2] 区间")
        return cls(
            diet=diet,
            weights=weights,
            emphasize=emphasize,
            deemphasize=deemphasize,
            strict_nutrition=bool(data.get("strict_nutrition", False)),
            cooking_oil_scale=oil_scale,
            **limits,
        )

    def effective_oil_scale(self) -> float:
        return self.cooking_oil_scale if self.cooking_oil_scale is not None else DIET_OIL_SCALE[self.diet]

    def effective_limits(self) -> dict[str, float]:
        preset = DIET_PRESETS[self.diet]
        return {
            "sodium_limit_mg": self.sodium_limit_mg if self.sodium_limit_mg is not None else float(preset["sodium_limit_mg"]),
            "fat_limit_g": self.fat_limit_g if self.fat_limit_g is not None else float(preset["fat_limit_g"]),
            "calorie_limit_kcal": self.calorie_limit_kcal if self.calorie_limit_kcal is not None else float(preset["calorie_limit_kcal"]),
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "diet": self.diet,
            "diet_name_zh": DIET_PRESETS[self.diet]["name_zh"],
            "sodium_limit_mg": self.sodium_limit_mg,
            "fat_limit_g": self.fat_limit_g,
            "calorie_limit_kcal": self.calorie_limit_kcal,
            "effective_limits": self.effective_limits(),
            "weights": list(self.weights) if self.weights else None,
            "emphasize": list(self.emphasize),
            "deemphasize": list(self.deemphasize),
            "strict_nutrition": self.strict_nutrition,
            "cooking_oil_scale": self.effective_oil_scale(),
        }


@dataclass
class NutritionReport:
    sodium_mg: float
    fat_g: float
    calories_kcal: float
    protein_g: float
    limits: dict[str, float]
    compliant: bool
    violations: list[str] = field(default_factory=list)
    breakdown: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "sodium_mg": round(self.sodium_mg, 1),
            "fat_g": round(self.fat_g, 1),
            "calories_kcal": round(self.calories_kcal, 1),
            "protein_g": round(self.protein_g, 1),
            "limits": {k: round(v, 1) for k, v in self.limits.items()},
            "compliant": self.compliant,
            "violations": list(self.violations),
            "breakdown": self.breakdown,
        }


def resolve_weights(template_key: str, profile: NutritionProfile | None) -> tuple[float, float, float]:
    """在味型默认权重上叠加饮食模式与感官偏好，返回归一化三元组。"""
    templates = load_templates()
    if template_key not in templates:
        raise ValueError(f"未知味型模板：{template_key}")
    if profile is None:
        return templates[template_key].weights
    if profile.weights is not None:
        w = list(profile.weights)
    else:
        w = list(templates[template_key].weights)
        if profile.diet == "low_sodium":
            w[1] += 0.05  # 减盐后用香气补偿
            w[2] -= 0.05
        elif profile.diet == "low_fat":
            w[2] += 0.05  # 减脂后更强调味觉层次
            w[1] -= 0.05
        idx = {"color": 0, "aroma": 1, "taste": 2}
        for ch in profile.emphasize:
            w[idx[ch]] += 0.08
        for ch in profile.deemphasize:
            w[idx[ch]] -= 0.08
    w = [max(0.05, x) for x in w]
    s = sum(w)
    return (w[0] / s, w[1] / s, w[2] / s)


def estimate_nutrition(
    ingredients: Iterable[str],
    calls: Iterable[Any],
    profile: NutritionProfile | None = None,
    entities: dict[str, FoodEntity] | None = None,
) -> NutritionReport:
    """基于食材实测库与算子参数估算单份钠、脂肪、热量与蛋白质。"""
    prof = profile or NutritionProfile()
    keys = list(dict.fromkeys(ingredients))
    assays = load_assays() if entities is None else {k: e.assay for k, e in entities.items()}
    chain = normalize_calls(calls)
    unknown = [k for k in keys if k not in assays]
    if unknown:
        raise ValueError(f"食材缺少检测/文献记录：{', '.join(unknown)}")

    sodium = 0.0
    fat = 0.0
    calories = 0.0
    protein = 0.0
    oil_scale = prof.effective_oil_scale()
    breakdown: list[dict[str, Any]] = []

    def add(source: str, na: float, f: float, kcal: float, prot: float = 0.0) -> None:
        nonlocal sodium, fat, calories, protein
        sodium += na
        fat += f
        calories += kcal
        protein += prot
        breakdown.append({"source": source, "sodium_mg": round(na, 1), "fat_g": round(f, 2), "kcal": round(kcal, 1)})

    # 1. 以投入克重折算每 100g 参考值。没有执行轨迹时保留参考份量。
    grams_by_key = {k: assays[k].serving_g if entities is None else entities[k].mass_g for k in keys}
    for key in keys:
        a = assays[key]
        factor = grams_by_key[key] / 100.0
        add(f"食材·{a.name_zh}", a.sodium_mg * factor, a.fat_g * factor, a.calories_per_100g * factor, a.protein_g * factor)

    # 2. 算子中的调料与用油
    for call in chain:
        p = call.params
        sym = call.symbol
        targets = [k for k in (call.ingredients or keys) if k in grams_by_key]
        conc = float(p.get("concentration", 1.0)) if sym == "Sauce" else 1.0

        if sym == "Marinate":
            salt_pct = float(p.get("salt_pct", Marinate.default_params["salt_pct"]))
            # 腌制盐分按 60% 吸收计入成品
            salt_g = sum(grams_by_key[k] for k in dict.fromkeys(targets)) * salt_pct / 100.0 * 0.6
            add("腌制·盐", salt_g * SODIUM_PER_G["salt"], 0.0, 0.0)
        elif sym == "Base":
            salt_g = float(p.get("salt", 0.0)) * 2.0
            soy_g = float(p.get("soy", 0.0)) * 12.0
            add("底味·盐/生抽", salt_g * SODIUM_PER_G["salt"] + soy_g * SODIUM_PER_G["soy"], 0.0, (salt_g + soy_g) * 2.0)
        elif sym == "Aromatics":
            kinds = p.get("kinds") or []
            if isinstance(kinds, str):
                kinds = [kinds]
            na = 0.0
            kcal = 0.0
            if "douban" in kinds:
                na += 12.0 * SODIUM_PER_G["douban"]
                kcal += 24.0
            if "pickled_chili" in kinds:
                na += 10.0 * SODIUM_PER_G["pickled_chili"]
                kcal += 12.0
            oil_g = float(p.get("oil_g", 5.0)) * oil_scale
            add("炝锅·油/酱料", na, oil_g, oil_g * 9.0 + kcal)
        elif sym == "Sauce":
            ratio = p.get("ratio") or {}
            if not isinstance(ratio, dict):
                ratio = {}
            na = 0.0
            f_sauce = 0.0
            kcal = 0.0
            grams = {
                "duojiao": 40.0, "pickled_chili": 25.0, "douban": 20.0,
                "soy": 12.0, "salt": 1.0, "sichuan_pepper_oil": 6.0,
            }
            for key, val in ratio.items():
                if key not in grams:
                    continue
                g = float(val) * grams[key] * conc
                na += g * SODIUM_PER_G.get(key, 0.0)
                if key == "sichuan_pepper_oil":
                    f_sauce += g
                kcal += g * 2.0
            # 复合酱基底钠（ratio 为空或非标准时仍计入）
            from sfol.operators.seasoning import SAUCE_PROFILES
            base_salty = SAUCE_PROFILES.get(str(p.get("kind", "light")), {}).get("salty", 0.0)
            na += base_salty * 450.0 * conc
            add("复合味·酱汁", na, f_sauce, kcal + (8.0 * conc if base_salty > 0 else 0.0))
        elif sym == "Coat" and p.get("oil"):
            oil_g = 3.0 * max(1, len(targets)) * oil_scale
            add("上浆·油", 0.0, oil_g, oil_g * 9.0)
        elif sym in COOKING_OIL_G:
            oil_g = COOKING_OIL_G[sym] * oil_scale
            add(f"烹调·{sym}用油", 0.0, oil_g, oil_g * 9.0)
        elif sym == "OilFinish":
            oil_g = float(p.get("amount", 0.18)) * 10.0 * oil_scale
            add("修饰·明油", 0.0, oil_g, oil_g * 9.0)
        elif sym == "Finish" and str(p.get("kind", "")) in ("sesame_oil", "sichuan_pepper_oil"):
            oil_g = 4.0 * oil_scale
            add("后调·香油", 0.0, oil_g, oil_g * 9.0)

    limits = prof.effective_limits()
    violations: list[str] = []
    if sodium > limits["sodium_limit_mg"]:
        violations.append(f"钠 {sodium:.0f}mg 超出上限 {limits['sodium_limit_mg']:.0f}mg")
    if fat > limits["fat_limit_g"]:
        violations.append(f"脂肪 {fat:.1f}g 超出上限 {limits['fat_limit_g']:.1f}g")
    if calories > limits["calorie_limit_kcal"]:
        violations.append(f"热量 {calories:.0f}kcal 超出上限 {limits['calorie_limit_kcal']:.0f}kcal")

    return NutritionReport(
        sodium_mg=sodium,
        fat_g=fat,
        calories_kcal=calories,
        protein_g=protein,
        limits=limits,
        compliant=not violations,
        violations=violations,
        breakdown=breakdown,
    )


def nutrition_penalty(report: NutritionReport, profile: NutritionProfile | None = None) -> float:
    """软约束扣分；strict_nutrition=True 时由剪枝处理，不再扣分。"""
    prof = profile or NutritionProfile()
    if prof.strict_nutrition:
        return 0.0
    ratios = (
        report.sodium_mg / report.limits["sodium_limit_mg"] - 1.0,
        report.fat_g / report.limits["fat_limit_g"] - 1.0,
        report.calories_kcal / report.limits["calorie_limit_kcal"] - 1.0,
    )
    weights = (14.0, 14.0, 6.0)
    return min(25.0, sum(max(0.0, r) * w for r, w in zip(ratios, weights)))


def nutrition_diagnosis(report: NutritionReport, profile: NutritionProfile | None = None) -> list[str]:
    """把营养超限翻译为可执行的算子调整建议。"""
    if report.compliant:
        return []
    prof = profile or NutritionProfile()
    msgs: list[str] = []
    na_msg = next((v for v in report.violations if v.startswith("钠")), None)
    fat_msg = next((v for v in report.violations if v.startswith("脂肪")), None)
    kcal_msg = next((v for v in report.violations if v.startswith("热量")), None)
    if na_msg:
        msgs.append(f"营养·低钠：{na_msg}；建议下调 Marinate.salt_pct、去掉 Sauce.ratio.soy 或降低剁椒/豆瓣用量")
    if fat_msg:
        msgs.append(f"营养·低脂：{fat_msg}；建议改用 StirFry_slide/StirFry_dry、减少用油或去掉 OilFinish/Coat.oil")
    if kcal_msg and not na_msg and not fat_msg:
        msgs.append(f"营养·热量：{kcal_msg}；建议减少高脂食材份量或烹调用油")
    if prof.strict_nutrition:
        msgs.append("营养硬约束已开启：不合规候选将在生成阶段被剪枝")
    return msgs


def profile_defaults() -> dict[str, Any]:
    return {
        "version": "0.2.0",
        "diets": {key: {"name_zh": val["name_zh"], **{k: v for k, v in val.items() if k != "name_zh"}} for key, val in DIET_PRESETS.items()},
        "cooking_oil_g": COOKING_OIL_G,
        "diet_oil_scale": DIET_OIL_SCALE,
        "sodium_per_g": SODIUM_PER_G,
        "note": "营养值为基于食材文献库与算子参数的估算，非实验室实测；可设置自定义上限与严格剪枝模式",
    }
