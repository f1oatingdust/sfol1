"""自然语言投影：把算子链翻译成人能照着做的从头到尾制作流程（v0.2 增强）。

输入 ingredients + calls + template，输出备料份量、分阶段步骤说明、各环节参考用时、
火候小贴士与可一键复制的纯文本。明确区分算子标称参数与刀工/抓匀等参考估算时长。
"""

from __future__ import annotations

from typing import Any, Iterable

from sfol.assays import load_assays
from sfol.engine import normalize_calls
from sfol.operators.registry import get_operator
from sfol.state import load_ingredients, load_templates

SPICE_ZH = {
    "scallion": "葱段/葱花", "garlic": "蒜", "ginger": "姜片", "dried_chili": "干辣椒段",
    "sichuan_pepper": "花椒", "douban": "郫县豆瓣酱", "pickled_chili": "泡椒",
}
FINISH_ZH = {
    "scallion": "葱花", "sesame_oil": "香油", "sesame": "熟白芝麻",
    "sichuan_pepper_oil": "花椒油", "vinegar": "香醋", "pepper": "白胡椒粉",
}
OIL_ZH = {"sesame": "芝麻油（香油）", "chili": "红油/辣椒油", "sichuan_pepper": "花椒油"}
DUST_ZH = {"sesame": "熟白芝麻", "sichuan_pepper": "花椒面", "cumin": "孜然粉", "peanut": "花生碎"}
PLATE_ZH = {"lettuce": "生菜叶", "bok_choy": "焯熟的青菜", "scallion": "葱段", "onion": "洋葱丝"}
SAUCE_KIND_ZH = {
    "duojiao": "剁椒酱汁", "yuxiang": "鱼香汁", "gongbao": "宫保荔枝味汁", "mala": "麻辣汁",
    "tangcu": "糖醋汁", "light": "清鲜调味汁", "soy_paste": "酱香汁",
}
RATIO_LABEL_ZH = {
    "duojiao": "剁椒", "soy": "生抽", "sugar": "白糖", "vinegar": "香醋", "wine": "料酒",
    "pickled_chili": "泡椒", "douban": "豆瓣酱", "chili": "辣椒粉/辣椒", "salt": "盐",
    "sichuan_pepper": "花椒", "sichuan_pepper_oil": "花椒油", "soy_paste": "甜面酱/黄豆酱",
}

STAGE_NAMES = {
    "prep": "第一步 · 备料与预处理",
    "aroma": "第二步 · 上灶炝锅",
    "cook": "第三步 · 主料热加工（下锅烹饪）",
    "sauce": "第四步 · 复合调味与收汁",
    "finish": "第五步 · 出锅前后修饰",
}


def _num(params: dict[str, Any], key: str, default: float) -> float:
    try:
        return float(params.get(key, default))
    except (TypeError, ValueError):
        return default


def _fmt_duration(seconds: float) -> str:
    s = int(round(seconds))
    if s >= 60:
        return f"{max(1, int(round(s / 60)))} 分钟"
    return f"{s} 秒"


def _thickness_text(mm: float) -> str:
    if mm >= 10:
        cm = mm / 10.0
        cm_str = f"{cm:.1f}".rstrip("0").rstrip(".")
        return f"{mm:g} 毫米（约 {cm_str} 厘米）"
    return f"{mm:g} 毫米"


def _target_names(call, specs: dict[str, Any], all_keys: list[str]) -> str:
    keys = call.ingredients if call.ingredients else []
    if not keys:
        return "锅中食材"
    parts = [specs[k].name_zh if k in specs else k for k in keys]
    return "、".join(parts)


def _stage_of(call) -> str:
    sym = call.symbol
    op = get_operator(sym)
    if sym == "Aromatics":
        return "aroma"
    if op.phase == "P" or sym == "Base":
        return "prep"
    if op.phase == "C":
        return "cook"
    if sym in ("Sauce", "Thicken") or (op.phase == "S" and sym != "Finish"):
        return "sauce"
    return "finish"


_STAGE_ORDER = {"prep": 0, "aroma": 1, "cook": 2, "sauce": 3, "finish": 4}


def _describe_call(call, specs: dict[str, Any]) -> tuple[str, str, float, str]:
    """返回 (自然语言说明, 操作要点, 标称时长秒, 计入的计时桶)。"""
    sym = call.symbol
    p = call.params
    t = _target_names(call, specs, [])

    if sym == "Slice":
        mm = _num(p, "thickness_mm", 5.0)
        if p.get("shape") == "strip":
            return f"将{t}切成截面约 {mm:g} × {mm:g} mm 的长条。", "尽量粗细一致", 0.0, "prep"
        hint = "厚薄尽量切一致；切得越薄，下锅熟得越快，受热时间要相应缩短"
        return f"将{t}切成约 {_thickness_text(mm)}厚的薄片（刀工备料参考约 1–2 分钟）。", hint, 0.0, "prep"

    if sym == "Dice":
        mm = _num(p, "size_mm", 10.0)
        return f"将{t}切成约 {mm:g} 毫米见方的小丁（刀工备料参考约 2 分钟）。", "颗粒大小统一，入口口感一致、受热均匀", 0.0, "prep"

    if sym == "Marinate":
        salt = _num(p, "salt_pct", 0.8)
        starch = _num(p, "starch_pct", 2.0)
        mins = _num(p, "time_min", 5.0)
        tender = "（含少量嫩化酶/酸）" if p.get("tenderizer") else ""
        text = f"把{t}放入碗中，加占食材重约 {salt:g}% 的盐、{starch:g}% 的淀粉{tender}抓匀上浆，静置腌制 {mins:g} 分钟。"
        hint = "抓至表面微微发黏有滑膜即可；盐已让肉底味入透，后面下锅别放重盐"
        return text, hint, mins * 60.0, "marinate"

    if sym == "Blanch":
        temp = _num(p, "temp_c", 96.0)
        sec = _num(p, "duration_s", 30.0)
        text = f"烧一锅水至 {temp:g}°C，下{t}焯水 {sec:g} 秒，捞出后冲凉水或摊开沥干。"
        hint = "焯水能去涩护色、预先断生；务必沥干水分，否则下锅会溅油、降温出水"
        return text, hint, sec, "prep"

    if sym == "Coat":
        starch = _num(p, "starch_pct", 2.0)
        egg_part = "、少量蛋液" if p.get("egg") else ""
        oil_part = "和少许封油（防粘连）" if p.get("oil") else ""
        text = f"给{t}均匀裹上一层保护浆：拌入约 {starch:g}% 的淀粉{egg_part}{oil_part}（抓匀参考约 1 分钟）。"
        hint = "浆衣薄而匀即可，太厚会糊口、掩盖肉味"
        return text, hint, 0.0, "prep"

    if sym == "Dust":
        starch = _num(p, "starch_pct", 4.0)
        text = f"在{t}表面薄薄拍上一层淀粉（用量约为食材的 {starch:g}%），抖掉多余浮粉（参考约 1 分钟）。"
        hint = "表面干爽更易起壳焦化，拍粉后别久放出水"
        return text, hint, 0.0, "prep"

    if sym == "Beat":
        sec = _num(p, "duration_s", 20.0)
        text = f"把{t}打散拌匀，搅拌约 {sec:g} 秒至蛋液质地均匀、微微起泡。"
        hint = "充分打散但不必打发过度，炒出来更蓬松细嫩"
        return text, hint, sec, "prep"

    if sym == "Base":
        salt = _num(p, "salt", 0.35)
        soy = _num(p, "soy", 0.15)
        wine = _num(p, "wine", 0.1)
        parts = []
        if salt: parts.append(f"盐 {salt:g}")
        if soy: parts.append(f"生抽 {soy:g}")
        if wine: parts.append(f"料酒 {wine:g}（去腥增香）")
        text = f"给{t}简单调个底味：拌入{'、'.join(parts) or '少量盐'}，拌匀后腌置片刻（约 2–3 分钟）。"
        hint = "底味宜轻，主味靠后面的复合酱汁"
        return text, hint, 0.0, "prep"

    if sym == "Aromatics":
        kinds = p.get("kinds") or ["garlic"]
        if isinstance(kinds, str):
            kinds = [kinds]
        names = "、".join(SPICE_ZH.get(str(k), str(k)) for k in kinds)
        temp = _num(p, "temp_c", 165.0)
        sec = _num(p, "duration_s", 12.0)
        text = f"锅烧热后倒入适量底油，油温热至约 {temp:g}°C 时下{names}炝锅，保持中火煸香约 {sec:g} 秒。"
        hint = "炒到香味扑鼻、颜色微黄即可下主料，切忌焦黑发苦"
        return text, hint, sec, "aroma"

    if sym == "StirFry_high":
        temp = _num(p, "temp_c", 190.0)
        sec = _num(p, "duration_s", 45.0)
        toss = _num(p, "toss_hz", 1.5)
        toss_desc = f"高频快速翻炒（约 {toss:g} 次/秒）" if toss >= 1.2 else "保持翻动防粘锅"
        text = f"保持大火，油温约 {temp:g}°C 时把{t}下锅爆炒 {sec:g} 秒，期间{toss_desc}。"
        hint = "炒到边缘微带焦色、中心刚断生即可，久炒容易变老出水"
        return text, hint, sec, "cook"

    if sym == "StirFry_slide":
        temp = _num(p, "temp_c", 150.0)
        sec = _num(p, "duration_s", 60.0)
        text = f"锅里留底油，保持中油温约 {temp:g}°C，下{t}滑炒约 {sec:g} 秒，轻轻推散至全部变色滑嫩。"
        hint = "滑炒油温不宜过高，避免脱浆；观察食材刚断生即出锅或转下一步"
        return text, hint, sec, "cook"

    if sym == "StirFry_dry":
        temp = _num(p, "temp_c", 175.0)
        sec = _num(p, "duration_s", 120.0)
        text = f"采用少油（或干锅）方式，约 {temp:g}°C 下{t}煸炒 {sec:g} 秒（约 {_fmt_duration(sec)}），把水分慢慢煸干煸香。"
        hint = "前段把水汽炒干，后段才有干香和微焦感；注意翻底防局部糊底"
        return text, hint, sec, "cook"

    if sym == "PanFry":
        temp = _num(p, "temp_c", 180.0)
        sec = _num(p, "duration_s", 120.0)
        side = "先煎接触锅底的一面" if p.get("contact", "bottom") == "bottom" else "注意单面受热"
        text = f"锅中放油烧热至约 {temp:g}°C，放入{t}煎制约 {sec:g} 秒（{_fmt_duration(sec)}），{side}。"
        hint = "下锅后先别急着翻动，等底面金黄结壳再翻面/起锅，不易碎且色泽漂亮"
        return text, hint, sec, "cook"

    if sym == "DoubleFry":
        t1, s1 = _num(p, "t1_c", 165.0), _num(p, "t1_s", 90.0)
        t2, s2 = _num(p, "t2_c", 195.0), _num(p, "t2_s", 35.0)
        text = (f"准备油炸{t}，分两段进行：第一锅油温 {t1:g}°C 下料浸炸 {s1:g} 秒至熟透，捞出沥油；"
                f"油温升高到 {t2:g}°C 后再回锅复炸 {s2:g} 秒至外壳金黄酥脆，立即捞出控油。")
        hint = "两段之间捞出停一下让水汽散掉，第二段短时高温专门逼脆外皮"
        return text, hint, s1 + s2, "cook"

    if sym == "Sauce":
        kind = str(p.get("kind", "light"))
        kind_zh = SAUCE_KIND_ZH.get(kind, kind)
        conc = _num(p, "concentration", 1.0)
        ratio = p.get("ratio") if isinstance(p.get("ratio"), dict) else {}
        labels = [RATIO_LABEL_ZH.get(str(k), str(k)) for k in ratio.keys()]
        detail = "、".join(labels) if labels else kind_zh
        conc_text = "偏浓" if conc >= 1.2 else ("偏淡" if conc <= 0.6 else "常规浓度")
        text = f"把{t}都推匀后，调入准备好的{kind_zh}（配料：{detail}，{conc_text}），快速翻炒至酱汁均匀裹住食材并稍稍收汁。"
        hint = "收汁至汤汁变少变亮即可，先尝一口咸淡再决定是否补盐或糖"
        return text, hint, 45.0, "finish"

    if sym == "Thicken":
        starch = _num(p, "starch_pct", 1.0)
        temp = _num(p, "temp_c", 100.0)
        text = f"开大火让锅中汤汁保持沸腾（约 {temp:g}°C），淋入用水淀粉调好的薄芡（干淀粉约占 {starch:g}%），边淋边轻推至芡汁透明光亮。"
        hint = "勾芡前确保锅里有足够汤汁且沸腾，太稠可补少量热水"
        return text, hint, 30.0, "finish"

    if sym == "Finish":
        kind = str(p.get("kind", "scallion"))
        name = FINISH_ZH.get(kind, kind)
        extra = "沿锅边烹入" if kind == "vinegar" else "撒入/淋入"
        text = f"在出锅前的最后十几秒，{extra}少许{name}，稍微翻匀即可离火装盘。"
        hint = "后调香料挥发快，最后放才能留住最鲜活的香气"
        return text, hint, 10.0, "finish"

    if sym == "OilFinish":
        oil = OIL_ZH.get(str(p.get("oil_type", "sesame")), str(p.get("oil_type", "sesame")))
        amount = _num(p, "amount", 0.15)
        text = f"装盘后趁菜还热，在表面均匀淋上少许明油（{oil}，少量即可）提亮色泽并增香（{amount:g} 份参考量）。"
        hint = "明油贵在少量，只提亮不发腻"
        return text, hint, 10.0, "finish"

    if sym == "DustFinish":
        kind = str(p.get("kind", "sesame"))
        text = f"最后在菜面上薄薄撒上一层{DUST_ZH.get(kind, kind)}，增加香气层次和表面颗粒口感。"
        hint = "量要少、撒匀，别盖住菜本身的色泽"
        return text, hint, 10.0, "finish"

    if sym == "Plate":
        base = PLATE_ZH.get(str(p.get("base", "lettuce")), str(p.get("base", "lettuce")))
        text = f"取一只盘子，用{base}铺底，将炒好的菜整齐盛在上面，稍沥去多余汁水再上桌。"
        hint = "垫底能吸收多余汁水并衬托颜色，卖相更清爽"
        return text, hint, 20.0, "finish"

    raise ValueError(f"无法投影未知算子：{sym}")


def _batch_plan(tagged, keys, specs):
    """单锅串行时间轴。等待仅含其他批次的标称热加工时间。"""
    events = []
    held = {}
    clock = 0.0
    hot = [(i, c) for i, (_, c, stage) in enumerate(tagged) if stage == "cook"]
    for pos, (idx, call) in enumerate(hot):
        group = list(dict.fromkeys(call.ingredients or keys))
        if pos + 1 < len(hot):
            nxt = hot[pos + 1][1].ingredients or keys
        else:
            nxt = group
        for k in group:
            if k in held:
                events.append((idx, "return", k, clock - held.pop(k)))
        clock += _describe_call(call, specs)[2]
        for k in group:
            if k not in nxt or call.symbol == "DoubleFry":
                held[k] = clock
                if call.symbol != "DoubleFry":
                    events.append((idx, "hold", k, 0))
    if hot and hot[-1][0] + 1 < len(tagged):
        idx = hot[-1][0] + 1
        for k, start in held.items():
            events.append((idx, "return" if tagged[idx][2] == "sauce" else "combine", k, clock - start))
    return events


def project_recipe(
    name: str,
    ingredients: Iterable[str],
    calls: Iterable[Any],
    template: str = "duojiao",
) -> dict[str, Any]:
    """把食材与算子链投影为从头到尾的自然语言制作流程。"""
    specs = load_ingredients()
    templates = load_templates()
    keys = list(ingredients)
    if not keys:
        raise ValueError("ingredients 不能为空")
    unknown = [k for k in keys if k not in specs]
    if unknown:
        raise ValueError(f"未知食材：{', '.join(unknown)}")
    if template not in templates:
        raise ValueError(f"未知味型模板：{template}")
    chain = normalize_calls(calls)
    # 提前校验算子符号
    for c in chain:
        get_operator(c.symbol)

    tpl = templates[template]
    assays = load_assays()
    prep_ingredients = []
    for k in keys:
        serving = assays[k].serving_g if k in assays else 100.0
        role = "调味料" if specs[k].category == "调味料" else ("点缀配料" if specs[k].category == "坚果" else "主料/配菜")
        prep_ingredients.append({"key": k, "name_zh": specs[k].name_zh, "serving_g": round(serving), "role": role})

    # 按厨房工作流稳定分组：备料 → 炝锅 → 热加工 → 调味收汁 → 出锅修饰
    tagged = [(idx, c, _stage_of(c)) for idx, c in enumerate(chain)]
    tagged.sort(key=lambda item: (_STAGE_ORDER[item[2]], item[0]))

    events = _batch_plan(tagged, keys, specs)
    buckets = {"prep": 0.0, "marinate": 0.0, "aroma": 0.0, "cook": 0.0, "finish": 0.0}
    steps = []
    for i, (_, c, stage_key) in enumerate(tagged, start=1):
        text, hint, duration_s, bucket = _describe_call(c, specs)
        before, after = [], []
        for idx, action, key, wait in events:
            if idx != i - 1:
                continue
            label = specs[key].name_zh
            if action == "hold":
                after.append(f"将{label}盛出备用。")
            else:
                verb = "回锅" if action == "return" else "合盘"
                delay = f"（其间其他批次加热约 {wait:g} 秒）" if wait else ""
                before.append(f"将{label}{verb}{delay}。")
        text = "".join(before) + text + "".join(after)
        buckets[bucket] = buckets.get(bucket, 0.0) + duration_s
        steps.append({
            "index": i,
            "stage": STAGE_NAMES[stage_key],
            "stage_key": stage_key,
            "symbol": c.symbol,
            "text": text,
            "hint": hint,
        })

    # 未显式给时长的刀工估算（仅用于总量参考）
    implicit_knife_s = sum(1 for s in steps if s["stage_key"] == "prep") * 45.0
    knife_and_marinate = buckets["prep"] + buckets["marinate"] + implicit_knife_s
    cook_total = buckets["aroma"] + buckets["cook"]
    finish_total = buckets["finish"]
    total_s = knife_and_marinate + cook_total + finish_total

    main_names = [specs[k].name_zh for k in keys if k != "duojiao"] or [specs[k].name_zh for k in keys]
    overview = (
        f"「{name}」为「{tpl.name_zh}」味型，以{'、'.join(main_names[:3])}为主，全程约 {_fmt_duration(total_s)}"
        f"（其中腌制约 {_fmt_duration(buckets['marinate'])}，腌制时可并行做其他备料），分为五个阶段共 {len(steps)} 步。"
    )

    # 汇总用到的调味料（用于备料参考）
    seasonings: list[str] = []
    for c in chain:
        if c.symbol == "Base":
            for key, label in (("salt", "盐"), ("soy", "生抽"), ("wine", "料酒")):
                if _num(c.params, key, 0.0) > 0 and label not in seasonings:
                    seasonings.append(label)
        if c.symbol == "Aromatics":
            kinds = c.params.get("kinds") or []
            if isinstance(kinds, str):
                kinds = [kinds]
            for k in kinds:
                label = SPICE_ZH.get(str(k), str(k))
                if label not in seasonings:
                    seasonings.append(label)
        if c.symbol == "Sauce":
            ratio = c.params.get("ratio") or {}
            for key in ratio.keys() if isinstance(ratio, dict) else []:
                label = RATIO_LABEL_ZH.get(str(key), str(key))
                if label not in seasonings:
                    seasonings.append(label)
        if c.symbol == "Thicken" and "水淀粉" not in seasonings:
            seasonings.append("水淀粉")

    tips: list[str] = []
    if events:
        tips.append("按单锅分批估算，等待未计入换油、升温和装盘用时，也未模拟离锅降温。")
    for k in keys:
        if specs[k].category == "坚果" and not any(stage == "cook" and
                (not c.ingredients or k in c.ingredients) for _, c, stage in tagged):
            tips.append(f"另备熟制的{specs[k].name_zh}，临出锅拌入。")
    syms = {c.symbol for c in chain}
    if "Blanch" in syms:
        tips.append("焯水食材出锅后迅速过冷水或摊凉沥干，能护住翠绿颜色与脆度。")
    if "Marinate" in syms or "Base" in syms:
        tips.append("剁椒、豆瓣酱等本身带咸，腌制底味要比平时炒菜略淡。")
    if "StirFry_high" in syms and "StirFry_slide" in syms:
        tips.append("先低温滑炒保嫩、再高温快炒出香时，注意两次之间把锅温拉开，避免肉片过老。")
    if "Thicken" in syms:
        tips.append("勾芡前尝一下汤汁咸淡：芡汁会浓缩咸味，偏咸时勾薄一点。")
    tips.append("本流程由算子链自动投影：火候温度为标称参数，刀工与收汁用时为参考估算。")

    times = {
        "prep_and_knife_seconds": round(knife_and_marinate),
        "marinate_seconds": round(buckets["marinate"]),
        "cook_seconds": round(cook_total),
        "finish_seconds": round(finish_total),
        "total_seconds": round(total_s),
        "prep_text": _fmt_duration(knife_and_marinate),
        "marinate_text": _fmt_duration(buckets["marinate"]),
        "cook_text": _fmt_duration(cook_total),
        "finish_text": _fmt_duration(finish_total),
        "total_text": _fmt_duration(total_s),
    }

    # 组装可直接复制的纯文本
    lines = [
        f"《{name}》制作流程（味型：{tpl.name_zh}）",
        f"参考用时：全程约 {times['total_text']}（备料含腌制约 {times['prep_text']} / 上灶热加工约 {times['cook_text']} / 收汁出锅约 {times['finish_text']}；腌制期间可并行备料）",
        "",
        "【食材准备】",
    ]
    for item in prep_ingredients:
        prep = specs[item["key"]].prep_hint
        lines.append(f"- {item['name_zh']} 约 {item['serving_g']}g（{item['role']}）" + prep)
    if seasonings:
        lines.append(f"- 调味料参考：{'、'.join(seasonings)}")
    lines.append("")

    current_stage = None
    for st in steps:
        if st["stage"] != current_stage:
            current_stage = st["stage"]
            lines.append(f"【{current_stage}】")
        lines.append(f"{st['index']}. {st['text']}")
        lines.append(f"   要点：{st['hint']}")

    lines.extend(["", "【小贴士】"])
    lines.extend(f"- {t}" for t in tips)

    return {
        "name": name,
        "template": template,
        "template_name_zh": tpl.name_zh,
        "overview": overview,
        "batch_events": [{"step": idx + 1, "action": action, "ingredient": k,
                          "wait_s": round(wait, 2)} for idx, action, k, wait in events],
        "ingredients_list": prep_ingredients,
        "seasonings": seasonings,
        "estimated_times": times,
        "steps": steps,
        "tips": tips,
        "text": "\n".join(lines),
    }
