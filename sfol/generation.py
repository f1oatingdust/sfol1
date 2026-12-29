"""纯原语组合菜品生成：不依赖任何预置菜谱骨架。

生成思路（Program Synthesis + Local Evolution）：
1. 原语语法采样：按食材类别（肉类/水产/蛋类/豆制品/蔬菜/根茎/菌菇）从 P/C/S/M
   注册原语中随机采样操作、目标分组与连续参数，并采样 Aromatics/Sauce/Finish/M 原语。
2. 拓扑偏序排序：保证 Base→P→Aromatics→C→Sauce→Thicken→Finish→M 的可行顺序。
3. 硬约束与营养剪枝后，以完整三通道评分作为适应度，进行局部进化：
   - 参数扰动（温度/时间/浓度/盐量），Slice 厚度变化按 T_cook ∝ thickness² 联动热加工时间；
   - 原语替换（同热力学允许集合内替换 C 原语、替换调味原语、增删 P/M 原语）；
   - 原语交叉（两条已合成链在 C/S 边界交换尾段）。
"""

from __future__ import annotations

import copy
import json
import random
from typing import Any, Iterable

from sfol.constraints import check_constraints
from sfol.nutrition import NutritionProfile, estimate_nutrition
from sfol.operators.registry import get_operator
from sfol.operators.seasoning import AROMATIC_PROFILES, SAUCE_PROFILES, Finish
from sfol.operators.finish import DustFinish
from sfol.scoring import ScoreReport, evaluate_recipe, explain_report
from sfol.state import clamp, load_ingredients, load_templates

FLAVOR_PREFIX = {
    "duojiao": "剁椒", "yuxiang": "鱼香", "gongbao": "宫保", "mala": "麻辣",
    "tangcu": "糖醋", "qingchao": "清炒", "jiangxiang": "酱爆",
}
SHORT_LABEL = {
    "pork": "肉片", "pork_belly": "五花肉", "pork_neck": "梅花肉", "pork_mince": "肉末",
    "pork_liver": "猪肝", "beef": "牛肉", "beef_slice": "肥牛", "lamb": "羊肉",
    "chicken": "鸡块", "chicken_breast": "鸡胸", "chicken_thigh": "鸡腿", "egg": "鸡蛋",
    "shrimp": "虾仁", "fish_fillet": "鱼片", "sea_bass": "鲈鱼", "hairtail": "带鱼",
    "squid": "鱿鱼", "tofu": "豆腐", "firm_tofu": "老豆腐", "dried_tofu": "香干",
}


def _call(symbol: str, ingredients: list[str] | None = None, params: dict[str, Any] | None = None) -> dict[str, Any]:
    op = get_operator(symbol)
    resolved = dict(op.default_params)
    if params:
        resolved.update(params)
    return {"symbol": symbol, "ingredients": list(ingredients or []), "params": resolved, "phase": op.phase}


def topological_order(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按偏序规则重排原语链；同组保持原相对顺序。

    顺序：Base → P 预处理 → Aromatics 炝锅 → C 热加工 → Sauce → Thicken → Finish → M 修饰。
    """
    def rank(c: dict[str, Any]) -> tuple[int, int]:
        sym = c["symbol"]
        phase = c.get("phase") or get_operator(sym).phase
        if sym == "Base":
            return (-2, 0)
        if phase == "P":
            return (-1, 0)
        if sym == "Aromatics":
            return (0, 0)
        if phase == "C":
            return (1, 0)
        if phase == "S":
            return (2, {"Sauce": 0, "Thicken": 1, "Finish": 2}.get(sym, 0))
        return (3, 0)

    return sorted(copy.deepcopy(calls), key=rank)


def _role(key: str, specs: dict[str, Any]) -> str:
    cat = specs[key].category
    if cat in ("肉类", "水产"):
        return "meat"
    if cat == "蛋类":
        return "egg"
    if cat == "豆制品":
        return "tofu"
    if cat == "调味料":
        return "condiment"
    if cat == "坚果":
        return "nut"
    if cat == "根茎":
        return "root"
    if cat == "菌菇":
        return "fungi"
    return "veg"


def _short_name(key: str, specs: dict[str, Any]) -> str:
    if key in SHORT_LABEL:
        return SHORT_LABEL[key]
    return specs[key].name_zh.split("(")[0][:4]


def _dish_name(keys: list[str], chain: list[dict[str, Any]]) -> str:
    specs = load_ingredients()
    sauce = next((c for c in chain if c["symbol"] == "Sauce"), None)
    kind = (sauce["params"].get("kind") if sauce else None) or "qingchao"
    prefix = FLAVOR_PREFIX.get(kind, "")
    craft_char = {"StirFry_high": "爆", "StirFry_slide": "滑", "StirFry_dry": "煸", "PanFry": "煎", "DoubleFry": "酥"}
    c_calls = [c for c in chain if c["symbol"] in craft_char]
    mains = [k for k in keys if _role(k, specs) not in ("condiment", "nut")] or list(keys)
    labels = [_short_name(k, specs) for k in mains]
    for i, key in enumerate(mains):
        if _role(key, specs) == "meat":
            cut = next((c["symbol"] for c in reversed(chain)
                        if c["symbol"] in ("Slice", "Dice") and key in c["ingredients"]), None)
            if cut:
                labels[i] = labels[i].rstrip("片块丁") + ("丁" if cut == "Dice" else "片")
    if not mains:
        return f"{prefix}自由组合"
    if len(mains) == 1:
        own = next((c for c in c_calls if mains[0] in c["ingredients"]), c_calls[0] if c_calls else None)
        ch = craft_char.get(own["symbol"], "") if own else ""
        return f"{prefix}{ch}{labels[0]}"
    if len(mains) == 2:
        chars = []
        for k in mains:
            own = next((c for c in c_calls if k in c["ingredients"] and len(c["ingredients"]) == 1), None) or next((c for c in c_calls if k in c["ingredients"]), None)
            chars.append(craft_char.get(own["symbol"], "炒") if own else "炒")
        second = "炒" if chars[1] == chars[0] else chars[1]
        return f"{prefix}{chars[0]}{labels[0]}{second}{labels[1]}"
    return f"{prefix}{labels[0]}{labels[1]}等{len(mains)}样"


def _allowed_c_symbols(template_key: str) -> list[str]:
    mt = load_templates()[template_key].maillard_target
    pool = ["StirFry_high", "StirFry_slide", "StirFry_dry", "PanFry", "DoubleFry"]
    if mt > 0.55:
        pool.remove("StirFry_slide")
    if mt < 0.25:
        pool = [s for s in pool if s not in ("StirFry_dry", "DoubleFry")]
    return pool


def _prepared_mm(key, specs, prep):
    for c in reversed(prep):
        if key in c["ingredients"] and c["symbol"] in ("Slice", "Dice"):
            param = "size_mm" if c["symbol"] == "Dice" else "thickness_mm"
            return float(c["params"][param])
    return specs[key].initial.thickness_mm


def _sample_c(symbol: str, targets: list[str], specs: dict[str, Any], rng: random.Random, prep=()) -> dict[str, Any]:
    roles = {_role(k, specs) for k in targets}
    avg_th = sum(_prepared_mm(k, specs, prep) for k in targets) / max(1, len(targets))
    thick_scale = clamp((max(3.0, avg_th) / 6.0) ** 0.8, 0.75, 1.8)
    if symbol == "StirFry_high":
        base = 36 if roles & {"veg", "fungi"} and not roles & {"meat", "tofu"} else 60
        return _call(symbol, targets, {"temp_c": round(rng.uniform(178, 194)), "duration_s": round(base * thick_scale * rng.uniform(0.8, 1.3)), "toss_hz": round(rng.uniform(1.0, 1.8), 1)})
    if symbol == "StirFry_slide":
        return _call(symbol, targets, {"temp_c": round(rng.uniform(145, 158)), "duration_s": round(56 * thick_scale * rng.uniform(0.85, 1.25)), "toss_hz": round(rng.uniform(1.0, 1.5), 1)})
    if symbol == "StirFry_dry":
        return _call(symbol, targets, {"temp_c": round(rng.uniform(165, 184)), "duration_s": round(rng.uniform(90, 150) * thick_scale), "toss_hz": round(rng.uniform(0.6, 1.0), 1)})
    if symbol == "PanFry":
        dur = round(rng.uniform(75, 125) * thick_scale)
        return _call(symbol, targets, {"temp_c": round(rng.uniform(172, 188)), "duration_s": dur, "contact": "bottom"})
    return _call(symbol, targets, {"t1_c": round(rng.uniform(158, 172)), "t1_s": round(rng.uniform(55, 90) * thick_scale), "t2_c": round(rng.uniform(192, 205)), "t2_s": round(rng.uniform(22, 36))})


def _sample_prep(key: str, rng: random.Random, salt_scale: float = 1.0) -> list[dict[str, Any]]:
    specs = load_ingredients()
    role = _role(key, specs)
    out: list[dict[str, Any]] = []
    if role == "egg":
        out.append(_call("Beat", [key], {"duration_s": round(rng.uniform(15, 25))}))
    elif role == "meat":
        if specs[key].form == "solid":
            if rng.random() < 0.72:
                lo, hi = (5.0, 11.0) if key in ("fish_fillet", "sea_bass", "hairtail", "chicken_thigh") else (2.5, 5.5)
                out.append(_call("Slice", [key], {"thickness_mm": round(rng.uniform(lo, hi), 1)}))
            else:
                out.append(_call("Dice", [key], {"size_mm": round(rng.uniform(9, 16), 1)}))
        if rng.random() < 0.65:
            salt = round(rng.uniform(0.35, 0.85) * salt_scale, 2)
            out.append(_call("Marinate", [key], {"salt_pct": salt, "starch_pct": round(rng.uniform(1.2, 3.0), 1), "time_min": round(rng.uniform(4, 10)), "tenderizer": key in ("beef", "beef_slice", "lamb") and rng.random() < 0.25}))
        if rng.random() < 0.35:
            out.append(_call("Coat", [key], {"starch_pct": round(rng.uniform(1.5, 3.0), 1), "egg": False, "oil": True}))
    elif role == "tofu":
        if rng.random() < 0.8:
            out.append(_call("Slice", [key], {"thickness_mm": round(rng.uniform(6, 12), 1)}))
        else:
            out.append(_call("Dice", [key], {"size_mm": round(rng.uniform(12, 20), 1)}))
        if rng.random() < 0.35:
            out.append(_call("Dust", [key], {"starch_pct": round(rng.uniform(3, 5), 1)}))
    elif role in ("veg", "root", "fungi"):
        if specs[key].form == "solid":
            th = round(rng.uniform(4, 9) if role != "root" else rng.uniform(4, 8), 1)
            out.append(_call("Dice", [key], {"size_mm": round(rng.uniform(10, 18), 1)}) if rng.random() < 0.25 else _call("Slice", [key], {"thickness_mm": th}))
        hard = key in ("potato", "carrot", "green_bean", "yardlong_bean", "lotus_root", "sweet_potato", "snow_peas", "broccoli", "cauliflower", "bitter_melon")
        if hard and rng.random() < 0.45:
            out.append(_call("Blanch", [key], {"temp_c": round(rng.uniform(95, 99)), "duration_s": round(rng.uniform(25, 55))}))
    return out


def _sauce_kind_for(template_key: str, keys: list[str], rng: random.Random) -> str:
    if "duojiao" in keys:
        return "duojiao"
    hint = load_templates()[template_key].sauce_hint.get("kind", "light")
    if rng.random() < 0.78:
        return hint if hint in SAUCE_PROFILES else "light"
    return rng.choice(["light", "soy_paste", hint if hint in SAUCE_PROFILES else "light"])


def _finish_kind_for(template_key: str, rng: random.Random) -> str:
    pools = {
        "duojiao": ["scallion", "sesame_oil"], "yuxiang": ["scallion", "vinegar"], "gongbao": ["scallion", "sesame"],
        "mala": ["sichuan_pepper_oil", "scallion", "pepper"], "tangcu": ["sesame", "scallion"],
        "qingchao": ["scallion", "sesame_oil", "sesame"], "jiangxiang": ["scallion", "sesame_oil"],
    }
    return rng.choice(pools.get(template_key, ["scallion", "sesame_oil"]))


def _synthesize_primitives(
    keys: list[str],
    template_key: str,
    rng: random.Random,
    profile: NutritionProfile | None = None,
) -> list[dict[str, Any]]:
    """从空链出发纯随机组合 P/C/S/M 原语，不读取任何菜谱模板。"""
    specs = load_ingredients()
    tpl = load_templates()[template_key]
    salt_scale = 0.6 if (profile is not None and "sodium" in profile.diet) else 1.0
    mains = [k for k in keys if _role(k, specs) not in ("condiment", "nut")]
    if not mains:
        mains = list(keys)

    chain: list[dict[str, Any]] = []
    for k in mains:
        chain.extend(_sample_prep(k, rng, salt_scale=salt_scale))

    if rng.random() < 0.3:
        chain.append(_call("Base", [], {"salt": round(rng.uniform(0.15, 0.35) * salt_scale, 2), "soy": round(rng.uniform(0.0, 0.14), 2), "wine": round(rng.uniform(0.04, 0.12), 2)}))

    if rng.random() < 0.86:
        palettes = {
            "qingchao": ["garlic", "scallion", "ginger"], "duojiao": ["garlic", "scallion"], "yuxiang": ["garlic", "ginger", "scallion"],
            "gongbao": ["dried_chili", "sichuan_pepper", "ginger"], "mala": ["douban", "sichuan_pepper", "dried_chili", "garlic"],
            "tangcu": ["ginger", "scallion"], "jiangxiang": ["scallion", "ginger", "douban"],
        }
        pool = [k for k in palettes.get(template_key, ["garlic"]) if k in AROMATIC_PROFILES]
        kinds = rng.sample(pool, rng.randint(1, min(3, len(pool))))
        chain.append(_call("Aromatics", [], {"kinds": kinds, "temp_c": round(rng.uniform(152, 176)), "duration_s": round(rng.uniform(8, 15))}))

    allowed_c = _allowed_c_symbols(template_key)
    strategy = rng.choice(["together", "by_role", "split"]) if len(mains) > 1 else "single"
    groups: list[list[str]] = []
    if strategy in ("together", "single"):
        groups = [list(mains)]
    elif strategy == "by_role":
        buckets: dict[str, list[str]] = {}
        for k in mains:
            buckets.setdefault(_role(k, specs), []).append(k)
        groups = list(buckets.values())
    else:
        groups = [[k] for k in mains]

    for g in groups:
        roles = {_role(k, specs) for k in g}
        weights: list[float] = []
        for s in allowed_c:
            w = 1.0
            if "meat" in roles:
                w *= 3.0 if s in ("StirFry_slide", "StirFry_high", "PanFry") else 0.7
            if "tofu" in roles:
                w *= 3.2 if s == "PanFry" else 1.4
            if roles <= {"veg", "root", "fungi"}:
                w *= 3.5 if s == "StirFry_high" else (2.0 if s == "StirFry_dry" else 0.4)
            weights.append(w)
        sym = rng.choices(allowed_c, weights=weights, k=1)[0]
        chain.append(_sample_c(sym, g, specs, rng, chain))

    if len(groups) > 1 and rng.random() < 0.45:
        chain.append(_call("StirFry_high", list(mains), {"temp_c": round(rng.uniform(180, 192)), "duration_s": round(rng.uniform(16, 28)), "toss_hz": 1.5}))

    s_kind = _sauce_kind_for(template_key, keys, rng)
    hint_ratio = dict(tpl.sauce_hint.get("ratio", {}))
    ratio = dict(hint_ratio) if s_kind == tpl.sauce_hint.get("kind") else {}
    conc = round(rng.uniform(0.85, 1.12), 2)
    chain.append(_call("Sauce", [], {"kind": s_kind, "concentration": conc, "ratio": ratio}))
    if rng.random() < 0.42:
        chain.append(_call("Thicken", [], {"starch_pct": round(rng.uniform(0.8, 1.4), 1), "temp_c": 100.0}))
    if rng.random() < 0.88:
        chain.append(_call("Finish", [], {"kind": _finish_kind_for(template_key, rng)}))

    low_fat = profile is not None and "fat" in profile.diet
    if not low_fat and rng.random() < 0.32:
        oil = "sesame" if template_key not in ("mala", "gongbao") else rng.choice(["sesame", "chili", "sichuan_pepper"])
        chain.append(_call("OilFinish", [], {"oil_type": oil, "amount": round(rng.uniform(0.1, 0.2), 2)}))
    if rng.random() < 0.18:
        dk = rng.choice(list(DustFinish.PROFILES.keys()))
        if template_key == "qingchao" and dk in ("cumin", "sichuan_pepper"):
            dk = "sesame"
        chain.append(_call("DustFinish", [], {"kind": dk}))
    if rng.random() < 0.08:
        chain.append(_call("Plate", [], {"base": "lettuce"}))

    return topological_order(chain)


def _mutate_primitives(
    chain: list[dict[str, Any]],
    keys: list[str],
    template_key: str,
    rng: random.Random,
    mode: str = "mutate",
) -> list[dict[str, Any]]:
    """在算子原语层面做局部变异（父代均来自原语合成，非预置菜谱）。"""
    cand = copy.deepcopy(chain)
    allowed_c = _allowed_c_symbols(template_key)
    specs = load_ingredients()
    action = rng.choice(["param", "swap_c", "season", "prep"] if mode in ("auto", "compose") else
                        ["param", "param", "prep", "swap_c"] if mode == "mutate" else
                        ["param", "season"] if mode == "hybridize" else ["season", "season", "param"])

    if action == "param" and cand:
        cs = [c for c in cand if get_operator(c["symbol"]).phase == "C"]
        target_pool = cs or cand
        item = rng.choice(target_pool)
        sym = item["symbol"]
        if sym == "DoubleFry":
            item["params"]["t1_s"] = round(max(20.0, float(item["params"]["t1_s"]) * rng.uniform(0.8, 1.2)))
            item["params"]["t2_s"] = round(max(10.0, float(item["params"]["t2_s"]) * rng.uniform(0.8, 1.2)))
        elif "duration_s" in item["params"]:
            # 若为热加工且对应食材有 Slice，做 T_cook ∝ thickness² 的耦合扰动
            p_items = [c for c in cand if c["symbol"] == "Slice" and set(c["ingredients"]) & set(item["ingredients"])]
            if p_items and get_operator(sym).phase == "C" and rng.random() < 0.4:
                p = rng.choice(p_items)
                old_th = float(p["params"]["thickness_mm"])
                new_th = round(clamp(old_th * rng.uniform(0.8, 1.25), 2.0, 20.0), 1)
                p["params"]["thickness_mm"] = new_th
                factor = (new_th / old_th) ** 2
                for c in cand:
                    if get_operator(c["symbol"]).phase == "C" and set(c["ingredients"]) & set(p["ingredients"]) and "duration_s" in c["params"]:
                        c["params"]["duration_s"] = round(max(12.0, float(c["params"]["duration_s"]) * factor))
            else:
                item["params"]["duration_s"] = round(max(10.0, float(item["params"]["duration_s"]) * rng.uniform(0.8, 1.22)))
                if "temp_c" in item["params"]:
                    item["params"]["temp_c"] = round(float(item["params"]["temp_c"]) + rng.uniform(-10, 10))
        elif "concentration" in item["params"]:
            item["params"]["concentration"] = round(clamp(float(item["params"]["concentration"]) * rng.uniform(0.85, 1.15), 0.3, 2.0), 2)
    elif action == "swap_c":
        idxs = [i for i, c in enumerate(cand) if get_operator(c["symbol"]).phase == "C"]
        if idxs:
            i = rng.choice(idxs)
            targets = cand[i]["ingredients"] or [k for k in keys if _role(k, specs) not in ("condiment", "nut")]
            cand[i] = _sample_c(rng.choice(allowed_c), list(targets), specs, rng, cand)
    elif action == "season":
        pick = rng.choice(["Finish", "Thicken", "Sauce"])
        has = [i for i, c in enumerate(cand) if c["symbol"] == pick]
        if pick == "Finish":
            if has and rng.random() < 0.65:
                cand[has[0]]["params"]["kind"] = _finish_kind_for(template_key, rng)
            elif not has:
                cand.append(_call("Finish", [], {"kind": _finish_kind_for(template_key, rng)}))
            elif has and rng.random() < 0.35:
                cand.pop(has[0])
        elif pick == "Thicken":
            if has:
                cand.pop(has[0])
            else:
                cand.append(_call("Thicken", [], {"starch_pct": 1.0, "temp_c": 100.0}))
        elif pick == "Sauce" and has:
            cand[has[0]]["params"]["concentration"] = round(clamp(float(cand[has[0]]["params"].get("concentration", 1.0)) + rng.uniform(-0.18, 0.18), 0.4, 1.8), 2)
    elif action == "prep":
        mains = [k for k in keys if _role(k, specs) not in ("condiment", "nut")] or list(keys)
        k = rng.choice(mains)
        choice = rng.choice(["Blanch", "Dust", "Marinate", "drop_p"])
        if choice == "drop_p":
            cand = [c for c in cand if not (c["symbol"] in ("Blanch", "Dust", "Coat") and k in c["ingredients"])]
        else:
            if choice == "Blanch":
                new_p = _call("Blanch", [k], {"temp_c": 97.0, "duration_s": 30.0})
            elif choice == "Dust":
                new_p = _call("Dust", [k], {"starch_pct": 4.0})
            else:
                new_p = _call("Marinate", [k], {"salt_pct": 0.6, "starch_pct": 2.0, "time_min": 6.0, "tenderizer": False}) if _role(k, specs) == "meat" else _call("Dust", [k], {"starch_pct": 3.5})
            cand = [c for c in cand if not (c["symbol"] == new_p["symbol"] and set(c["ingredients"]) & {k})]
            cand.append(new_p)
    return topological_order(cand)


def _crossover(a: list[dict[str, Any]], b: list[dict[str, Any]], rng: random.Random) -> list[dict[str, Any]]:
    """两条原语链在 C/S 边界交叉：交换热加工段或调味段后重排拓扑。"""
    def pc_part(chain: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [c for c in chain if c["phase"] == "P" or c["symbol"] in ("Aromatics", "Base") or c["phase"] == "C"]
    def s_part(chain: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [c for c in chain if c["phase"] in ("S", "M") and c["symbol"] not in ("Base", "Aromatics")]

    child = pc_part(a) + s_part(b) if rng.random() < 0.5 else pc_part(b) + s_part(a)
    return topological_order(child)


def _signature(chain: list[dict[str, Any]]) -> str:
    """包含食材与参数的链签名，使纯参数修复也能被迭代检测。"""
    return "|".join(
        f"{c['symbol']}({','.join(c['ingredients'])}){json.dumps(c.get('params', {}), sort_keys=True, ensure_ascii=False)}"
        for c in chain
    )


def _thermal_key(chain: list[dict[str, Any]]) -> tuple:
    """保留加工先后与分锅方式，忽略同锅顺序、调味和参数微调。"""
    return tuple((c["symbol"], tuple(sorted(c["ingredients"])))
                 for c in chain if get_operator(c["symbol"]).phase == "C")


def _serving_notes(keys, chain, specs):
    notes = [specs[k].name_zh + "：" + specs[k].prep_hint + "。" for k in keys if specs[k].prep_hint]
    groups = [set(group) for _, group in _thermal_key(chain)]
    if len(groups) > 1 and any(g != groups[0] for g in groups):
        notes.append("分批热加工时，先完成的一批盛出备用，合炒或统一调味时回锅。")
    nuts = [specs[k].name_zh for k in keys if _role(k, specs) == "nut"
            and not any(k in g for g in groups)]
    if nuts:
        notes.append("另备熟制的" + "、".join(nuts) + "，临出锅拌入以保留脆感。")
    return notes


def _struct_key(chain: list[dict[str, Any]]) -> tuple:
    """结构去重键：避免同一批候选只是温度差几度。"""
    return tuple((c["symbol"], tuple(c["ingredients"]), c["params"].get("kind", "")) for c in chain)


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
    specs = load_ingredients()
    main_keys = [k for k in keys if _role(k, specs) not in ("condiment", "nut")] or list(keys)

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
        hint = load_templates()[template_key].finish_hint
        if hint not in Finish.FINISH_PROFILES:
            hint = "scallion"
        candidate.append(_call("Finish", [], {"kind": hint}))

    # 营养定向修复（低钠 / 低脂）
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
                    candidate[first] = {"symbol": mode, "ingredients": list(main_keys), "params": params, "phase": "C"}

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
    max_rounds: int = 2,
    profile: NutritionProfile | dict[str, Any] | None = None,
    use_assays: bool = False,
    seed: int | None = None,
    solve_time: bool = False,
) -> list[dict[str, Any]]:
    """从算子原语自由组合、搜索、剪枝、评分并定向修复新菜候选（不使用预置菜谱）。"""
    specs = load_ingredients()
    keys = list(dict.fromkeys(core_ingredients))
    if not keys:
        raise ValueError("core_ingredients 不能为空")
    unknown = [k for k in keys if k not in specs]
    if unknown:
        raise ValueError(f"未知食材：{', '.join(unknown)}")
    templates = load_templates()
    if template not in templates:
        raise ValueError(f"未知味型模板：{template}")
    if mode not in ("auto", "compose", "mutate", "hybridize", "edit"):
        raise ValueError(f"未知生成模式：{mode}")

    rng = random.Random(seed)
    prof = NutritionProfile.from_dict(profile) if profile is not None else None
    strict_nut = prof is not None and prof.strict_nutrition

    scored_pool: dict[str, dict[str, Any]] = {}

    def evaluate_and_collect(chain: list[dict[str, Any]], m_label: str) -> None:
        chain = topological_order(chain)
        sig = _signature(chain)
        if sig in scored_pool:
            return
        if check_constraints(keys, chain, template, use_assays=use_assays):
            return
        report, _ = evaluate_recipe(
            _dish_name(keys, chain), keys, chain, template,
            novelty_lambda=novelty_lambda, check_feasibility=False, profile=prof, use_assays=use_assays,
        )
        if report.violations or (strict_nut and report.nutrition and not report.nutrition["compliant"]):
            return
        scored_pool[sig] = {"mode": m_label, "chain": chain, "report": report, "struct": _struct_key(chain)}

    # 1) 大规模原语语法采样（所有父代均来自原语组合，不读取预置菜谱）
    n_init = 72 if mode in ("auto", "compose") else 56
    for _ in range(n_init):
        m_label = rng.choice(["mutate", "hybridize", "edit"]) if mode == "auto" else mode
        evaluate_and_collect(_synthesize_primitives(keys, template, rng, profile=prof), m_label)

    # 2) 局部进化：围绕高分原语组合做参数/原语/交叉变异
    for _ in range(3):
        ranked = sorted(scored_pool.values(), key=lambda r: -r["report"].total)[:14]
        if not ranked:
            break
        for i in range(18):
            parent = rng.choice(ranked)["chain"]
            if (mode in ("hybridize", "auto") and i % 3 == 0) and len(ranked) >= 2:
                other = rng.choice(ranked)["chain"]
                child = _crossover(parent, other, rng)
                m_label = "hybridize"
            else:
                eff_mode = rng.choice(["mutate", "edit"]) if mode == "auto" else mode
                child = _mutate_primitives(parent, keys, template, rng, mode=eff_mode)
                m_label = eff_mode if mode == "auto" else mode
            evaluate_and_collect(child, m_label)

    # 3) 定向修复头部候选并优先返回结构多样的可行组合
    ranked = sorted(scored_pool.values(), key=lambda r: -r["report"].total)
    limit = max(count * 4, 16)
    top = ranked[:limit]
    routes = {_thermal_key(item["chain"]) for item in top}
    for item in ranked[limit:]:
        if len(routes) >= count or item["report"].total < ranked[0]["report"].total - 5:
            break
        route = _thermal_key(item["chain"])
        if route not in routes:
            routes.add(route)
            top.append(item)
    results: list[dict[str, Any]] = []
    seen_struct: set[tuple] = set()
    seen_sig: set[str] = set()

    repaired_items: list[tuple[str, list[dict[str, Any]], ScoreReport, list[str]]] = []
    timing = {}
    for item in top:
        init_v = check_constraints(keys, item["chain"], template, use_assays=use_assays)
        repaired, report = _iterative_repair(
            keys, item["chain"], template, novelty_lambda, max_rounds, profile=prof, use_assays=use_assays
        )
        if report.violations or (strict_nut and report.nutrition and not report.nutrition["compliant"]):
            continue
        if solve_time:
            from sfol.timing import solve_chain
            solved = solve_chain(keys, repaired, use_assays=use_assays)
            if solved is None:
                continue
            repaired, details = solved
            report, _ = evaluate_recipe(_dish_name(keys, repaired), keys, repaired, template,
                novelty_lambda=novelty_lambda, check_feasibility=True, profile=prof, use_assays=use_assays)
            if report.violations or (strict_nut and report.nutrition and not report.nutrition["compliant"]):
                continue
            timing[_signature(repaired)] = details
        repaired_items.append((item["mode"], repaired, report, init_v))

    repaired_items.sort(key=lambda item: -item[2].total)
    seen_routes = set()
    for priority in ("thermal", "structure", "fallback"):
        for m_label, chain, report, init_v in repaired_items:
            sig = _signature(chain)
            skey = _struct_key(chain)
            route = _thermal_key(chain)
            if priority == "thermal" and (route in seen_routes or
                    report.total < repaired_items[0][2].total - 5):
                continue
            if sig in seen_sig or (priority == "structure" and skey in seen_struct):
                continue
            seen_routes.add(route)
            seen_sig.add(sig)
            seen_struct.add(skey)
            results.append({
                "name": _dish_name(keys, chain),
                **({"timing": timing[sig]} if solve_time else {}),
                "mode": m_label,
                "ingredients": keys,
                "template": template,
                "calls": chain,
                "score": report.as_dict(),
                "initial_violations": init_v,
                "explanation": explain_report(report) + "".join(_serving_notes(keys, chain, specs)),
            })
            if len(results) >= max(1, count):
                break
        if len(results) >= max(1, count):
            break

    results.sort(key=lambda r: -r["score"]["total"])
    return results[: max(1, count)]
