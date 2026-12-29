"""菜品生成：变异 A / 杂交 B / 风味编辑 C + 硬约束剪枝 + 定向迭代修复。"""

from __future__ import annotations

import copy
from typing import Any, Iterable

from sfol.constraints import check_constraints
from sfol.engine import normalize_calls
from sfol.nutrition import NutritionProfile, estimate_nutrition
from sfol.operators.registry import get_operator
from sfol.scoring import ScoreReport, evaluate_recipe, explain_report
from sfol.state import load_ingredients, load_recipes, load_templates

NAME_PARTS = {
    "tofu": "豆腐", "firm_tofu": "老豆腐", "pork": "肉片", "pork_belly": "五花肉",
    "beef": "牛肉", "chicken": "鸡丁", "shrimp": "虾仁", "egg": "蛋",
    "green_pepper": "青椒", "bitter_melon": "苦瓜", "green_bean": "四季豆",
    "eggplant": "茄子", "potato": "土豆", "tomato": "番茄", "mushroom": "香菇",
    "bok_choy": "青菜", "duojiao": "剁椒", "peanut": "花生",
}

PROTEIN_KEYS = {"pork", "beef", "chicken", "shrimp"}
VEG_KEYS = {"green_pepper", "bitter_melon", "green_bean", "eggplant", "potato", "tomato", "mushroom", "bok_choy"}
TOFU_KEYS = {"tofu", "firm_tofu"}


def _call(symbol: str, ingredients: list[str] | None = None, params: dict[str, Any] | None = None) -> dict[str, Any]:
    op = get_operator(symbol)
    resolved = dict(op.default_params)
    if params:
        resolved.update(params)
    return {"symbol": symbol, "ingredients": list(ingredients or []), "params": resolved, "phase": op.phase}


def _default_prep(key: str) -> list[dict[str, Any]]:
    """按食材类别给出合理预处理段。"""
    if key in PROTEIN_KEYS:
        thickness = 4.0 if key == "shrimp" else 3.0
        return [
            _call("Slice", [key], {"thickness_mm": thickness}),
            _call("Marinate", [key], {"salt_pct": 0.6, "starch_pct": 2.0, "time_min": 5.0, "tenderizer": False}),
            _call("Coat", [key], {"starch_pct": 2.0, "egg": False, "oil": True}),
        ]
    if key in TOFU_KEYS:
        return [_call("Slice", [key], {"thickness_mm": 10.0})]
    if key == "bitter_melon":
        return [_call("Slice", [key], {"thickness_mm": 5.0}), _call("Blanch", [key], {"temp_c": 96.0, "duration_s": 30.0})]
    if key == "potato":
        return [_call("Slice", [key], {"thickness_mm": 6.0})]
    if key == "egg":
        return [_call("Beat", [key], {"duration_s": 20.0}), _call("Base", [key], {"salt": 0.35, "soy": 0.0, "wine": 0.0})]
    if key in VEG_KEYS:
        return [_call("Slice", [key], {"thickness_mm": 6.0})]
    return []


def _default_cook(key: str, template_key: str) -> list[dict[str, Any]]:
    """按食材类别与味型焦香目标给出热加工段。"""
    template = load_templates()[template_key]
    if key in TOFU_KEYS:
        return [_call("PanFry", [key], {"temp_c": 180.0, "duration_s": 120.0, "contact": "bottom"})]
    if key in PROTEIN_KEYS:
        if template.maillard_target > 0.55:
            return [_call("StirFry_high", [key], {"temp_c": 190.0, "duration_s": 60.0, "toss_hz": 1.5})]
        return [_call("StirFry_slide", [key], {"temp_c": 150.0, "duration_s": 60.0, "toss_hz": 1.2})]
    if key in ("green_bean", "potato") and template.maillard_target > 0.55:
        return [_call("StirFry_dry", [key], {"temp_c": 175.0, "duration_s": 150.0, "toss_hz": 0.8})]
    return [_call("StirFry_high", [key], {"temp_c": 190.0, "duration_s": 45.0, "toss_hz": 1.5})]


def _aromatics_for(template_key: str) -> dict[str, Any]:
    kinds = {
        "duojiao": ["garlic", "scallion"],
        "yuxiang": ["garlic", "ginger", "scallion"],
        "gongbao": ["dried_chili", "sichuan_pepper"],
        "mala": ["douban", "sichuan_pepper"],
        "tangcu": ["scallion", "ginger"],
        "qingchao": ["garlic"],
        "jiangxiang": ["scallion", "ginger"],
    }.get(template_key, ["garlic"])
    return _call("Aromatics", [], {"kinds": kinds, "temp_c": 165.0, "duration_s": 12.0})


def _seasoning_for(template_key: str) -> list[dict[str, Any]]:
    template = load_templates()[template_key]
    hint = template.sauce_hint
    sauce = _call("Sauce", [], {"kind": hint.get("kind", "light"), "concentration": 1.0, "ratio": hint.get("ratio", {})})
    out = [sauce]
    if hint.get("kind") not in ("light",):
        out.append(_call("Thicken", [], {"starch_pct": 1.0, "temp_c": 100.0}))
    if template.finish_hint:
        out.append(_call("Finish", [], {"kind": template.finish_hint}))
    return out


def topological_order(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按偏序规则重排算子链；同相位保持原相对顺序。"""
    def rank(c: dict[str, Any]) -> tuple[int, int]:
        sym = c["symbol"]
        phase = c.get("phase") or get_operator(sym).phase
        if sym == "Base":
            return (-1, 0)
        if sym == "Aromatics":
            return (0, 0)
        if phase == "P":
            return (1, 0)
        if phase == "C":
            return (2, 0)
        order = {"Sauce": 0, "Thicken": 1, "Finish": 2}
        if phase == "S":
            return (3, order.get(sym, 0))
        return (4, 0)

    return sorted(copy.deepcopy(calls), key=rank)


def _ensure_complete_chain(
    keys: list[str],
    calls: list[dict[str, Any]],
    template_key: str,
) -> list[dict[str, Any]]:
    """补齐缺失的预处理、炝锅与目标味型调味段，并重排拓扑。"""
    chain = copy.deepcopy(calls)
    main_keys = [k for k in keys if k != "duojiao"]
    has_finish = any(c["symbol"] == "Finish" for c in chain)
    has_sauce = any(c["symbol"] == "Sauce" for c in chain)
    # 若原链已有适配目标味型的 Sauce 与 Finish，则不覆盖，仅补缺
    template = load_templates()[template_key]
    for key in main_keys:
        if not any(c["symbol"] in ("Slice", "Dice", "Coat", "Marinate", "Blanch", "Beat", "Dust") and key in c["ingredients"] for c in chain):
            chain.extend(_default_prep(key))
        if not any(get_operator(c["symbol"]).phase == "C" and key in c["ingredients"] for c in chain):
            chain.extend(_default_cook(key, template_key))
    if not any(c["symbol"] == "Aromatics" for c in chain):
        chain.append(_aromatics_for(template_key))
    if not has_sauce or (chain and any(c["symbol"] == "Sauce" and c["params"].get("kind") != template.sauce_hint.get("kind") for c in chain)):
        chain = [c for c in chain if c["symbol"] not in ("Sauce", "Thicken", "Finish")]
        chain.extend(_seasoning_for(template_key))
    elif not has_finish:
        chain.append(_call("Finish", [], {"kind": template.finish_hint or "scallion"}))
    # Base 若存在需位于 Aromatics 之前；拓扑排序会处理
    return topological_order(chain)


def _by_category(key: str) -> str:
    if key in PROTEIN_KEYS:
        return "protein"
    if key in TOFU_KEYS:
        return "tofu"
    if key in VEG_KEYS or key == "egg":
        return "veg"
    return "other"


def _map_ingredients(source: tuple[str, ...] | list[str], keys: list[str]) -> dict[str, str]:
    """按同名 → 同类别 → 剩余顺序把种子菜谱食材映射到核心食材。"""
    specs = load_ingredients()
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for src in source:
        if src in keys:
            mapping[src] = src
            used.add(src)
    for src in source:
        if src in mapping:
            continue
        cat = _by_category(src)
        for k in keys:
            if k not in used and _by_category(k) == cat:
                mapping[src] = k
                used.add(k)
                break
    leftovers = [k for k in keys if k not in used]
    for src in source:
        if src not in mapping and leftovers:
            mapping[src] = leftovers.pop(0)
    return mapping


def _prep_c_segment(recipe: Any, keys: list[str]) -> list[dict[str, Any]]:
    """从种子菜谱抽取 P/C 段，并把食材按类别映射到当前核心食材。"""
    mapping = _map_ingredients(recipe.ingredients, keys)
    out = []
    for c in recipe.calls:
        op = get_operator(c["symbol"])
        if op.phase not in ("P", "C"):
            continue
        item = copy.deepcopy(c)
        item["ingredients"] = [mapping.get(k, k) for k in item["ingredients"]]
        item["phase"] = op.phase
        if item["ingredients"] and all(k in keys for k in item["ingredients"]):
            # 适用性过滤：例如不能把肉类的腌制/上浆套到豆腐上
            if op.applicable == "protein" and any(k not in PROTEIN_KEYS and k != "egg" for k in item["ingredients"]):
                continue
            out.append(item)
    return out


def mode_mutate(keys: list[str], template_key: str) -> list[list[dict[str, Any]]]:
    """模式 A：固定骨架，替换食材或算子，必要时补前置算子。"""
    recipes = load_recipes()
    templates = load_templates()
    mains = [k for k in keys if k != "duojiao"]
    candidates = []
    # 优先以同模板菜谱为骨架
    ranked = sorted(recipes.values(), key=lambda r: (r.template != template_key, -len(set(r.ingredients) & set(keys))))
    for base in ranked[:3]:
        chain = _prep_c_segment(base, keys)
        for key in mains:
            if key == "bitter_melon" and not any(c["symbol"] == "Blanch" and key in c["ingredients"] for c in chain):
                chain.append(_call("Blanch", [key], {"temp_c": 96.0, "duration_s": 30.0}))
            if key == "potato":
                for c in chain:
                    if c["symbol"] == "StirFry_high" and key in c["ingredients"]:
                        c["symbol"] = "StirFry_dry"
                        c["params"] = {"temp_c": 165.0, "duration_s": 140.0, "toss_hz": 0.8}
        if templates[template_key].maillard_target > 0.55:
            for c in chain:
                if c["symbol"] == "StirFry_slide":
                    c["symbol"] = "StirFry_high"
                    c["params"] = {"temp_c": 190.0, "duration_s": 55.0, "toss_hz": 1.5}
        candidates.append(_ensure_complete_chain(keys, chain, template_key))
    return candidates


def mode_hybridize(keys: list[str], template_key: str) -> list[list[dict[str, Any]]]:
    """模式 B：从两道种子菜谱各取一段 P/C 链拼接，统一注入目标味型 S 算子。"""
    recipes = list(load_recipes().values())
    candidates = []
    for r1 in recipes:
        for r2 in recipes:
            if r1.id == r2.id:
                continue
            overlap1 = len(set(r1.ingredients) & set(keys))
            overlap2 = len(set(r2.ingredients) & set(keys))
            if overlap1 == 0 or overlap2 == 0 or r1.id >= r2.id:
                continue
            seg = _prep_c_segment(r1, keys)
            # 合并段去重：同一食材沿用第一段，第二段仅补充不同食材或合并快炒
            seg2 = _prep_c_segment(r2, keys)
            covered = {k for c in seg for k in c["ingredients"]}
            for c in seg2:
                if c["symbol"] in ("Slice", "Dice", "Marinate", "Coat", "Blanch", "Dust", "Beat"):
                    if not any(k in covered for k in c["ingredients"]):
                        seg.append(c)
                        covered.update(c["ingredients"])
            if len(seg) < 2:
                continue
            candidates.append(_ensure_complete_chain(keys, seg, template_key))
    # 优先返回兼具两道菜工艺（多个 C 算子）的候选
    candidates.sort(key=lambda c: (-sum(1 for x in c if get_operator(x["symbol"]).phase == "C"), len(c)))
    return candidates[:6]


def mode_flavor_edit(keys: list[str], template_key: str) -> list[list[dict[str, Any]]]:
    """模式 C：保留主料与 C 算子，仅替换/叠加 S 算子迁移味型簇。"""
    recipes = sorted(load_recipes().values(), key=lambda r: -len(set(r.ingredients) & set(keys)))
    out = []
    for base in recipes[:3]:
        pc = _prep_c_segment(base, keys)
        chain = pc + _seasoning_for(template_key)
        out.append(_ensure_complete_chain(keys, chain, template_key))
    return out


def _dish_name(keys: list[str], chain: list[dict[str, Any]]) -> str:
    specs = load_ingredients()
    order = {"pork": 0, "beef": 0, "chicken": 0, "shrimp": 0, "tofu": 1, "firm_tofu": 1, "egg": 2}
    mains = sorted([k for k in keys if k != "duojiao" and k in specs], key=lambda k: (order.get(k, 3), keys.index(k)))
    prefix = "剁椒" if "duojiao" in keys else ""
    symbols = {c["symbol"] for c in chain}
    craft = "滑" if "StirFry_slide" in symbols else ("煎" if "PanFry" in symbols else ("煸" if "StirFry_dry" in symbols else ""))
    parts = [NAME_PARTS.get(k, specs[k].name_zh) for k in mains]
    if "pork" in mains and craft == "滑":
        parts = [p.replace("肉片", "肉") for p in parts]
        return f"{prefix}{craft}{''.join(parts)}"
    return f"{prefix}{craft}{''.join(parts)}" or "SFOL 新菜"


def _signature(chain: list[dict[str, Any]]) -> str:
    """包含食材与参数的链签名，使纯参数修复也能被迭代检测。"""
    import json
    return "|".join(
        f"{c['symbol']}({','.join(c['ingredients'])}){json.dumps(c.get('params', {}), sort_keys=True, ensure_ascii=False)}"
        for c in chain
    )


def _repair_once(
    keys: list[str],
    chain: list[dict[str, Any]],
    template_key: str,
    novelty_lambda: float,
    profile: NutritionProfile | dict[str, Any] | None = None,
    use_assays: bool = False,
) -> tuple[list[dict[str, Any]], ScoreReport]:
    """依据归因、诊断与营养约束做一次定向修复，仅当总分上升且新颖度不塌缩时接受。"""
    prof = NutritionProfile.from_dict(profile) if profile is not None else None
    baseline, _ = evaluate_recipe(
        _dish_name(keys, chain), keys, chain, template_key,
        novelty_lambda=novelty_lambda, check_feasibility=True, profile=prof, use_assays=use_assays,
    )
    candidate = copy.deepcopy(chain)

    for violation in baseline.violations:
        if "StirFry_slide" in violation:
            for c in candidate:
                if c["symbol"] == "StirFry_slide":
                    c["symbol"] = "StirFry_high"
                    c["params"] = {"temp_c": 185.0, "duration_s": 55.0, "toss_hz": 1.5}
        if "Thicken" in violation and "水分" in violation:
            candidate = [c for c in candidate if c["symbol"] != "Thicken"]
        if "时序违规" in violation:
            candidate = topological_order(candidate)

    text = " ".join(baseline.diagnosis)
    if "均匀度" in text or baseline.channels["color"] < 74:
        for c in candidate:
            if c["symbol"] == "PanFry":
                c["params"]["temp_c"] = max(150.0, float(c["params"].get("temp_c", 180.0)) - 10.0)
                c["params"]["duration_s"] = max(60.0, float(c["params"].get("duration_s", 120.0)) * 0.85)
        allow_oil_finish = prof is None or (prof.effective_oil_scale() >= 1.0 and not prof.strict_nutrition)
        if allow_oil_finish and not any(c["symbol"] == "OilFinish" for c in candidate) and "OilFinish" not in text:
            candidate.append(_call("OilFinish", [], {"oil_type": "sesame", "amount": 0.18}))
    if "咸度高于目标" in text:
        for c in candidate:
            if c["symbol"] == "Marinate" and "salt_pct" in c["params"]:
                c["params"]["salt_pct"] = max(0.2, float(c["params"]["salt_pct"]) * 0.5)
            if c["symbol"] == "Sauce" and isinstance(c["params"].get("ratio"), dict):
                c["params"]["ratio"].pop("soy", None)
    if ("缺少 Finish" in text or "层次度" in text) and not any(c["symbol"] == "Finish" for c in candidate):
        template = load_templates()[template_key]
        candidate.append(_call("Finish", [], {"kind": template.finish_hint or "scallion"}))

    # v0.2：营养定向修复（低钠 / 低脂）
    if prof is not None:
        nut = estimate_nutrition(keys, candidate, prof)
        if nut.sodium_mg > nut.limits["sodium_limit_mg"]:
            for c in candidate:
                if c["symbol"] == "Marinate" and "salt_pct" in c["params"]:
                    c["params"]["salt_pct"] = max(0.0, float(c["params"]["salt_pct"]) * 0.4)
                if c["symbol"] == "Base":
                    c["params"]["salt"] = float(c["params"].get("salt", 0.0)) * 0.3
                    c["params"]["soy"] = float(c["params"].get("soy", 0.0)) * 0.3
                if c["symbol"] == "Sauce":
                    c["params"]["concentration"] = max(0.3, float(c["params"].get("concentration", 1.0)) * 0.8)
                    ratio = c["params"].get("ratio")
                    if isinstance(ratio, dict):
                        ratio.pop("soy", None)
                        for k in ("duojiao", "pickled_chili", "douban", "salt"):
                            if k in ratio:
                                ratio[k] = round(float(ratio[k]) * 0.5, 4)
                        ratio.pop("soy", None)
        if nut.fat_g > nut.limits["fat_limit_g"]:
            candidate = [c for c in candidate if c["symbol"] != "OilFinish"]
            for c in candidate:
                if c["symbol"] == "Coat" and "oil" in c["params"]:
                    c["params"]["oil"] = False
                if c["symbol"] == "Aromatics":
                    c["params"]["oil_g"] = 1.0
                if c["symbol"] == "Finish" and c["params"].get("kind") in ("sesame_oil", "sichuan_pepper_oil"):
                    c["params"]["kind"] = "scallion"
                if c["symbol"] == "Sauce" and isinstance(c["params"].get("ratio"), dict):
                    c["params"]["ratio"].pop("sichuan_pepper_oil", None)
                if c["symbol"] in ("StirFry_high", "PanFry") and load_templates()[template_key].maillard_target >= 0.25:
                    c["symbol"] = "StirFry_dry"
                    c["params"] = {"temp_c": 175.0, "duration_s": 120.0, "toss_hz": 0.8}
            # 若仍超脂：把多条 C 算子合并为一次低油一锅炒（减少一次用油）
            if estimate_nutrition(keys, candidate, prof).fat_g > nut.limits["fat_limit_g"]:
                c_indices = [i for i, c in enumerate(candidate) if get_operator(c["symbol"]).phase == "C"]
                if len(c_indices) > 1:
                    mode = "StirFry_dry" if load_templates()[template_key].maillard_target >= 0.55 else "StirFry_slide"
                    params = (
                        {"temp_c": 175.0, "duration_s": 100.0, "toss_hz": 1.0}
                        if mode == "StirFry_dry"
                        else {"temp_c": 150.0, "duration_s": 90.0, "toss_hz": 1.2}
                    )
                    first = c_indices[0]
                    candidate = [c for i, c in enumerate(candidate) if i not in c_indices[1:]]
                    candidate[first] = {"symbol": mode, "ingredients": list(keys), "params": params, "phase": "C"}

    candidate = topological_order(candidate)
    if _signature(candidate) == _signature(chain):
        return chain, baseline
    revised, _ = evaluate_recipe(
        _dish_name(keys, candidate), keys, candidate, template_key,
        novelty_lambda=novelty_lambda, check_feasibility=True, profile=prof, use_assays=use_assays,
    )
    improved = revised.total > baseline.total + 0.05 and revised.novelty >= baseline.novelty * 0.85
    if prof is not None and prof.strict_nutrition and baseline.nutrition and revised.nutrition:
        if not baseline.nutrition["compliant"] and revised.nutrition["compliant"]:
            improved = True
    if improved:
        return candidate, revised
    return chain, baseline


def _iterative_repair(
    keys: list[str],
    chain: list[dict[str, Any]],
    template_key: str,
    novelty_lambda: float,
    max_rounds: int = 3,
    profile: NutritionProfile | dict[str, Any] | None = None,
    use_assays: bool = False,
) -> tuple[list[dict[str, Any]], ScoreReport]:
    current = chain
    report, _ = evaluate_recipe(
        _dish_name(keys, current), keys, current, template_key,
        novelty_lambda=novelty_lambda, check_feasibility=True, profile=profile, use_assays=use_assays,
    )
    for _ in range(max_rounds):
        nxt, next_report = _repair_once(
            keys, current, template_key, novelty_lambda, profile=profile, use_assays=use_assays
        )
        if _signature(nxt) == _signature(current):
            break
        current, report = nxt, next_report
    return current, report


def generate_candidates(
    core_ingredients: Iterable[str],
    template: str,
    mode: str = "auto",
    count: int = 5,
    novelty_lambda: float = 0.15,
    max_rounds: int = 3,
    profile: NutritionProfile | dict[str, Any] | None = None,
    use_assays: bool = False,
) -> list[dict[str, Any]]:
    """在算子空间中生成、剪枝、评分并迭代修复新菜候选。"""
    keys = list(core_ingredients)
    if not keys:
        raise ValueError("core_ingredients 不能为空")
    templates = load_templates()
    if template not in templates:
        raise ValueError(f"未知味型模板：{template}")
    if mode not in ("auto", "mutate", "hybridize", "edit"):
        raise ValueError(f"未知生成模式：{mode}")

    prof = NutritionProfile.from_dict(profile) if profile is not None else None
    modes = ["mutate", "hybridize", "edit"] if mode == "auto" else [mode]
    generators = {"mutate": mode_mutate, "hybridize": mode_hybridize, "edit": mode_flavor_edit}
    raw: list[tuple[str, list[dict[str, Any]]]] = []
    for m in modes:
        for chain in generators[m](keys, template):
            raw.append((m, chain))

    seen: set[str] = set()
    results: list[dict[str, Any]] = []
    for m, chain in raw:
        sig = _signature(chain)
        if sig in seen:
            continue
        seen.add(sig)
        violations = check_constraints(keys, chain, template, use_assays=use_assays)
        repaired, report = _iterative_repair(
            keys, chain, template, novelty_lambda, max_rounds, profile=prof, use_assays=use_assays
        )
        if report.violations:
            continue  # 硬约束剪枝：修复后仍不可行的候选直接剔除
        if prof is not None and prof.strict_nutrition and report.nutrition and not report.nutrition["compliant"]:
            continue  # 营养硬约束剪枝（低钠/低脂）
        name = _dish_name(keys, repaired)
        results.append(
            {
                "name": name,
                "mode": m,
                "ingredients": keys,
                "template": template,
                "calls": repaired,
                "score": report.as_dict(),
                "initial_violations": violations,
                "explanation": explain_report(report),
            }
        )
    if not results:
        fallback = _ensure_complete_chain(keys, [], template)
        repaired, report = _iterative_repair(
            keys, fallback, template, novelty_lambda, max_rounds, profile=prof, use_assays=use_assays
        )
        # 严格营养模式下，若兜底链仍不合规则不伪装成可行候选
        if prof is not None and prof.strict_nutrition and report.nutrition and not report.nutrition["compliant"]:
            return []
        results.append(
            {
                "name": _dish_name(keys, repaired),
                "mode": "auto",
                "ingredients": keys,
                "template": template,
                "calls": repaired,
                "score": report.as_dict(),
                "initial_violations": [],
                "explanation": explain_report(report),
            }
        )
    results.sort(key=lambda r: (-r["score"]["total"], r["name"]))
    return results[: max(1, count)]
