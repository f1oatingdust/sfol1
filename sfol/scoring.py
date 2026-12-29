"""色香味评分、能量聚合、算子归因与新颖度计算。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from sfol.constraints import check_constraints
from sfol.engine import ExecutionResult, aggregate_states, execute_chain, normalize_calls
from sfol.nutrition import (
    NutritionProfile,
    estimate_nutrition,
    nutrition_diagnosis,
    nutrition_penalty,
    resolve_weights,
)
from sfol.state import (
    FoodState,
    FlavorTemplate,
    clamp,
    cosine_similarity,
    delta_e76,
    load_ingredients,
    load_templates,
)


@dataclass
class ChannelScores:
    color: float
    aroma: float
    taste: float
    delta_e: float
    uniformity: float
    gloss: float
    taste_cos: float
    aroma_cos: float
    off_penalty: float
    layer_score: float
    aftertaste: float


def score_aggregate(agg: dict[str, Any], template: FlavorTemplate, has_finish: bool = False, has_thicken: bool = False) -> ChannelScores:
    """从聚合状态计算色/香/味三通道得分（0–100）。"""
    color = agg["color"]
    flavor = agg["flavor"]
    uniformity = float(agg["uniformity"])
    gloss = float(agg["gloss"])

    # 色通道：ΔE 色差 + 均匀度 + 光泽贴合度
    de = delta_e76(color, template.target_color)
    gloss_fit = 1.0 - min(1.0, abs(gloss - template.target_gloss))
    e_color = 100.0 * math.exp(-de / 24.0) * (0.60 + 0.40 * uniformity) * (0.85 + 0.30 * gloss_fit)

    # 香通道：轮廓余弦 + 强度贴合（防过量/不足）+ 维度覆盖 - 异味/后调惩罚
    aroma_vals = flavor.aroma()
    aroma_target = template.aroma_vector()
    aroma_cos = clamp(cosine_similarity(aroma_vals, aroma_target), 0.0, 1.0)
    aroma_fit = clamp(1.0 - sum(abs(a - b) for a, b in zip(aroma_vals, aroma_target)) / len(aroma_target))
    coverage = sum(
        clamp(flavor.get(dim) / max(target, 0.05))
        for dim, target in zip(("aromatic", "maillard", "fermented", "volatile"), aroma_target)
    ) / 4.0
    off_penalty = clamp(flavor.off_sum() * 2.0)
    finish_penalty = 0.0 if has_finish else 10.0
    e_aroma = clamp(
        100.0 * (0.40 * aroma_cos + 0.35 * aroma_fit + 0.25 * clamp(coverage))
        - 45.0 * off_penalty - finish_penalty,
        0.0, 100.0,
    )

    # 味通道：余弦相似度 + 强度贴合 + 层次度（主次分明）+ 回味
    taste_vals = flavor.taste()
    target_vals = template.taste_vector()
    taste_cos = clamp(cosine_similarity(taste_vals, target_vals), 0.0, 1.0)
    taste_fit = clamp(1.0 - sum(abs(a - b) for a, b in zip(taste_vals, target_vals)) / len(target_vals))
    mean_t = sum(taste_vals) / len(taste_vals)
    std_t = math.sqrt(sum((x - mean_t) ** 2 for x in taste_vals) / len(taste_vals))
    mean_target = sum(target_vals) / len(target_vals)
    std_target = math.sqrt(sum((x - mean_target) ** 2 for x in target_vals) / len(target_vals))
    ratio = std_t / max(std_target, 0.05)
    layer_score = clamp(1.0 - 0.55 * abs(math.log(max(ratio, 0.05))))
    aftertaste = clamp(0.30 + 0.38 * (1.0 if has_finish else 0.0) + 0.22 * (1.0 if has_thicken else 0.0) + 0.20 * flavor.get("umami"))
    e_taste = clamp(100.0 * (0.45 * taste_cos + 0.35 * taste_fit + 0.15 * layer_score + 0.05 * aftertaste), 0.0, 100.0)

    # 熟度适配：夹生(过生)或明显过熟时风味无法充分展开
    done = float(agg["done"])
    if done < 0.35 or done > 0.95:
        factor = 0.85
        e_aroma *= factor
        e_taste *= factor

    return ChannelScores(
        color=clamp(e_color, 0.0, 100.0),
        aroma=e_aroma,
        taste=e_taste,
        delta_e=de,
        uniformity=uniformity,
        gloss=gloss,
        taste_cos=taste_cos,
        aroma_cos=aroma_cos,
        off_penalty=off_penalty,
        layer_score=layer_score,
        aftertaste=aftertaste,
    )


def _ngrams(items: list[str], n: int = 2) -> set[tuple[str, ...]]:
    if len(items) < n:
        return {tuple(items)} if items else set()
    return {tuple(items[i : i + n]) for i in range(len(items) - n + 1)}


# 基础厨房常识邻接先验（表示常规衔接的概率质量，非具体菜谱）
BASELINE_BIGRAMS = {
    ("Slice", "Marinate"), ("Slice", "StirFry_high"), ("Slice", "StirFry_slide"),
    ("Dice", "StirFry_high"), ("Beat", "StirFry_high"), ("Marinate", "StirFry_slide"),
    ("Aromatics", "StirFry_high"), ("PanFry", "Sauce"), ("StirFry_high", "Sauce"),
    ("StirFry_slide", "Sauce"), ("Sauce", "Thicken"), ("Sauce", "Finish"), ("Thicken", "Finish"),
}


def compute_novelty(
    calls: Iterable[Any],
    ingredients: Iterable[str],
    exclude_id: str | None = None,
) -> float:
    """纯原语序列的新颖度（不依赖预置菜谱库）：邻接反常度 + 热加工技法多样性 + 分合组结构。

    取值 [0,1]：完全贴合家常最常规线性衔接时偏低，多原语混排、多段热加工与交叉组合时偏高。
    """
    del exclude_id
    symbols = [c.symbol for c in normalize_calls(calls)]
    if not symbols:
        return 1.0
    grams = _ngrams(symbols)
    if grams:
        rare_ratio = 1.0 - len(grams & BASELINE_BIGRAMS) / len(grams)
    else:
        rare_ratio = 0.0
    c_syms = {c.symbol for c in normalize_calls(calls) if c.symbol in ("StirFry_high", "StirFry_slide", "StirFry_dry", "PanFry", "DoubleFry")}
    tech_var = clamp(len(c_syms) / 3.0)
    c_calls = [c for c in normalize_calls(calls) if c.symbol in ("StirFry_high", "StirFry_slide", "StirFry_dry", "PanFry", "DoubleFry")]
    merged = sum(1 for c in c_calls if len(c.ingredients) > 1)
    group_ratio = (1.0 - merged / len(c_calls)) if c_calls else 0.0
    val = 0.52 * rare_ratio + 0.30 * tech_var + 0.18 * group_ratio
    return clamp(0.15 + 0.8 * val)


@dataclass
class ScoreReport:
    name: str
    template: str
    total: float
    channels: dict[str, float]
    details: ChannelScores
    novelty: float
    weights: tuple[float, float, float]
    novelty_lambda: float
    violations: list[str] = field(default_factory=list)
    attribution: list[dict[str, Any]] = field(default_factory=list)
    diagnosis: list[str] = field(default_factory=list)
    nutrition: dict[str, Any] | None = None
    profile_summary: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        out = {
            "name": self.name,
            "template": self.template,
            "total": round(self.total, 2),
            "sensory_base": round(sum(w * self.channels[k] for w, k in
                                      zip(self.weights, ("color", "aroma", "taste"))), 2),
            "novelty_bonus": round(self.novelty_lambda * 100 * self.novelty, 2),
            "channels": {k: round(v, 2) for k, v in self.channels.items()},
            "details": {
                "delta_e": round(self.details.delta_e, 2),
                "uniformity": round(self.details.uniformity, 3),
                "gloss": round(self.details.gloss, 3),
                "taste_cos": round(self.details.taste_cos, 3),
                "aroma_cos": round(self.details.aroma_cos, 3),
                "off_penalty": round(self.details.off_penalty, 3),
                "layer_score": round(self.details.layer_score, 3),
                "aftertaste": round(self.details.aftertaste, 3),
            },
            "novelty": round(self.novelty, 3),
            "weights": list(self.weights),
            "novelty_lambda": self.novelty_lambda,
            "violations": list(self.violations),
            "attribution": self.attribution,
            "diagnosis": list(self.diagnosis),
        }
        if self.nutrition is not None:
            out["nutrition"] = self.nutrition
        if self.profile_summary is not None:
            out["profile"] = self.profile_summary
        return out


def _build_diagnosis(
    report_channels: dict[str, float],
    details: ChannelScores,
    final_states: dict[str, FoodState],
    calls: list[Any],
    violations: list[str],
    template: FlavorTemplate,
) -> list[str]:
    msgs: list[str] = []
    for v in violations:
        msgs.append(f"硬约束：{v}")
    specs = load_ingredients()
    if details.uniformity < 0.78 or details.delta_e > 26:
        worst = min(final_states, key=lambda k: final_states[k].color_uniformity) if final_states else None
        label = specs[worst].name_zh if worst and worst in specs else "主料"
        msgs.append(f"色 {report_channels['color']:.0f}：{label}受热/煎制均匀度 {details.uniformity:.2f} 偏低，色差 ΔE={details.delta_e:.1f}；可调 PanFry 温度/时长或补 OilFinish")
    if details.off_penalty > 0.05:
        msgs.append(f"香 {report_channels['aroma']:.0f}：焦糊/异味维度激活 {details.off_penalty:.2f}，需降低高温时长")
    if not any(c.symbol == "Finish" for c in calls):
        msgs.append("香通道：缺少 Finish 后调，挥发性香气保留不足")
    if details.taste_cos < 0.80:
        msgs.append(f"味 {report_channels['taste']:.0f}：与「{template.name_zh}」目标轮廓余弦相似度 {details.taste_cos:.2f} 偏低，建议调整 Sauce 比例模板")
    agg = aggregate_states(final_states)
    if agg["flavor"].get("salty") > template.target_taste.get("salty", 1.0) * 1.25:
        msgs.append("味通道：咸度高于目标，建议下调 Marinate.salt_pct 或去掉 Sauce 中的额外生抽")
    if details.layer_score < 0.75:
        msgs.append(f"味通道：层次度 {details.layer_score:.2f} 不足，味型主次不清，可补 Finish 或调整复合味比例")
    return msgs


def evaluate_recipe(
    name: str,
    ingredients: Iterable[str],
    calls: Iterable[OperatorCall | dict[str, Any]],
    template_key: str,
    weights: Iterable[float] | None = None,
    novelty_lambda: float = 0.15,
    recipe_id: str | None = None,
    check_feasibility: bool = False,
    profile: NutritionProfile | dict[str, Any] | None = None,
    use_assays: bool = False,
    masses: dict[str, float] | None = None,
) -> tuple[ScoreReport, ExecutionResult]:
    """执行算子链并输出结构化评分、归因与诊断（v0.2 支持个体化 profile 与实测锚定）。"""
    keys = list(ingredients)
    chain = normalize_calls(calls)
    templates = load_templates()
    if template_key not in templates:
        raise ValueError(f"未知味型模板：{template_key}")
    template = templates[template_key]
    prof = NutritionProfile.from_dict(profile) if profile is not None else None
    if weights is not None:
        w = tuple(float(x) for x in weights)
        if len(w) != 3:
            raise ValueError("weights 必须包含色/香/味三个权重")
        w_sum = sum(w)
        w = tuple(x / w_sum for x in w) if w_sum > 0 else (0.25, 0.30, 0.45)
    else:
        w = resolve_weights(template_key, prof)

    violations = check_constraints(keys, chain, template_key, use_assays=use_assays) if check_feasibility else []
    result = execute_chain(keys, chain, strict=False, use_assays=use_assays, masses=masses)
    violations = list(dict.fromkeys(violations + result.violations))
    symbols = [c.symbol for c in chain]
    has_finish = "Finish" in symbols
    has_thicken = "Thicken" in symbols

    final_agg = aggregate_states(result.final_states)
    ch = score_aggregate(final_agg, template, has_finish, has_thicken)
    channels = {"color": ch.color, "aroma": ch.aroma, "taste": ch.taste}
    novelty = compute_novelty(chain, keys, exclude_id=recipe_id)
    violation_penalty = 8.0 * len(violations)

    nutrition_report = None
    nutrition_dict = None
    nut_penalty = 0.0
    if prof is not None:
        applied = [call for call, trace in zip(chain, result.traces) if not trace.skipped]
        nutrition_report = estimate_nutrition(keys, applied, prof, entities=result.entities)
        nutrition_dict = nutrition_report.as_dict()
        nut_penalty = nutrition_penalty(nutrition_report, prof)

    total = max(
        0.0,
        w[0] * ch.color + w[1] * ch.aroma + w[2] * ch.taste
        + novelty_lambda * 100.0 * novelty - violation_penalty - nut_penalty,
    )

    # 归因：单步执行前后三通道差分
    attribution_map: dict[str, dict[str, float]] = {}
    for trace in result.traces:
        if trace.skipped:
            continue
        before_states = {k: FoodState.from_dict(v) for k, v in trace.before.items()}
        after_states = {k: FoodState.from_dict(v) for k, v in trace.after.items()}
        prefix_syms = symbols[: trace.step - 1]
        b_ch = score_aggregate(
            aggregate_states(before_states), template, "Finish" in prefix_syms, "Thicken" in prefix_syms
        )
        a_ch = score_aggregate(
            aggregate_states(after_states), template, "Finish" in symbols[: trace.step], "Thicken" in symbols[: trace.step]
        )
        slot = attribution_map.setdefault(trace.symbol, {"color": 0.0, "aroma": 0.0, "taste": 0.0, "count": 0})
        slot["color"] += a_ch.color - b_ch.color
        slot["aroma"] += a_ch.aroma - b_ch.aroma
        slot["taste"] += a_ch.taste - b_ch.taste
        slot["count"] += 1

    attribution = [
        {
            "symbol": sym,
            "color": round(vals["color"], 2),
            "aroma": round(vals["aroma"], 2),
            "taste": round(vals["taste"], 2),
            "count": vals["count"],
        }
        for sym, vals in attribution_map.items()
    ]
    diagnosis = _build_diagnosis(channels, ch, result.final_states, chain, violations, template)
    if prof is not None and nutrition_report is not None:
        diagnosis.extend(nutrition_diagnosis(nutrition_report, prof))
        from sfol.standards import check_ratio_deviation
        sauce = next((c for c in chain if c.symbol == "Sauce"), None)
        if sauce is not None:
            dev = check_ratio_deviation(template_key, sauce.params.get("ratio"))
            if not dev["within_tolerance"]:
                diagnosis.append(
                    f"标准配比：Sauce 相对「{template.name_zh}」标准偏离 {dev['max_deviation']:.2f} > 容差 {dev['tolerance']:.2f}（{'；'.join(dev['suggestions'][:2])}）"
                )
    report = ScoreReport(
        name=name,
        template=template_key,
        total=total,
        channels=channels,
        details=ch,
        novelty=novelty,
        weights=w,
        novelty_lambda=novelty_lambda,
        violations=violations,
        attribution=attribution,
        diagnosis=diagnosis,
        nutrition=nutrition_dict,
        profile_summary=prof.as_dict() if prof is not None else None,
    )
    return report, result


def explain_report(report: ScoreReport) -> str:
    """生成类似设计文档 §4.3 的自然语言归因摘要。"""
    ch = report.channels
    top_attr = sorted(report.attribution, key=lambda x: abs(x["color"]) + abs(x["aroma"]) + abs(x["taste"]), reverse=True)[:3]
    parts = [
        f"{report.name}：排序总分 {report.total:.1f}（含新颖度加成 {report.novelty_lambda * 100 * report.novelty:.1f}，可超过100）。",
        f"色 {ch['color']:.0f}，香 {ch['aroma']:.0f}，味 {ch['taste']:.0f}，新颖度 {report.novelty:.2f}。",
    ]
    if top_attr:
        parts.append("主要归因算子：" + "、".join(f"{a['symbol']}(色{a['color']:+.1f}/香{a['aroma']:+.1f}/味{a['taste']:+.1f})" for a in top_attr) + "。")
    if report.diagnosis:
        parts.append("诊断：" + "；".join(report.diagnosis[:3]) + "。")
    return "".join(parts)
