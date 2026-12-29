"""算子库 P/C/S/M 行为与非线性动力学测试。"""

import pytest

from sfol.operators import OperatorContext, OperatorError, get_operator, list_operators, operator_catalog
from sfol.state import load_ingredients


def _ctx(key, symbol, params, targets=None):
    st = load_ingredients()[key].instantiate()
    return OperatorContext({key: st}, targets if targets is not None else [key], params), st


def test_registry_has_all_phases():
    catalog = operator_catalog()
    assert len(catalog) == 20
    assert {c["phase"] for c in catalog} == {"P", "C", "S", "M"}
    assert list_operators("C")[0].phase == "C"
    with pytest.raises(OperatorError):
        get_operator("NoSuchOperator")


def test_slice_thickness_couples_to_thermal():
    """P 与 C 强耦合：薄切比厚切更快熟化（T_cook ∝ thickness²）。"""
    ctx_thin, st_thin = _ctx("potato", "Slice", {"thickness_mm": 3.0})
    get_operator("Slice")(ctx_thin)
    ctx_thick, st_thick = _ctx("potato", "Slice", {"thickness_mm": 14.0})
    get_operator("Slice")(ctx_thick)
    get_operator("StirFry_high")(OperatorContext({"p": st_thin}, ["p"], {"temp_c": 190.0, "duration_s": 60.0}))
    get_operator("StirFry_high")(OperatorContext({"p": st_thick}, ["p"], {"temp_c": 190.0, "duration_s": 60.0}))
    assert st_thin.done > st_thick.done + 0.2
    assert st_thin.water < st_thick.water


def test_maillard_doubles_per_10c():
    """温度每 +10°C 美拉德速率约翻倍（固定厚度与时长）。"""
    from sfol.operators.thermal import integrate_thermal

    results = []
    for temp in (160.0, 170.0, 180.0):
        st = load_ingredients()["pork"].instantiate()
        st.thickness_mm = 8.0
        st.surface_oil = 0.0
        d = integrate_thermal(st, temp, 40.0, "high")
        results.append(d["maillard"])
    assert results[0] > 0 and results[1] > results[0] * 1.6 and results[2] > results[1] * 1.6


def test_preprocess_effects():
    ctx, st = _ctx("pork", "Marinate", {"salt_pct": 1.0, "starch_pct": 2.0, "time_min": 10.0, "tenderizer": True})
    get_operator("Marinate")(ctx)
    assert st.flavor.get("salty") > 0
    assert st.texture.hardness < load_ingredients()["pork"].initial.texture.hardness

    ctx, st = _ctx("bitter_melon", "Blanch", {"temp_c": 96.0, "duration_s": 45.0})
    get_operator("Blanch")(ctx)
    assert st.flavor.get("bitter") < load_ingredients()["bitter_melon"].initial.flavor.get("bitter")
    assert st.done > 0 and st.color.L > load_ingredients()["bitter_melon"].initial.color.L

    ctx, st = _ctx("egg", "Beat", {"duration_s": 25.0})
    get_operator("Beat")(ctx)
    assert st.color_uniformity > load_ingredients()["egg"].initial.color_uniformity


def test_thermal_modes_differ():
    """爆炒高焦香、滑炒高保水、煸炒高脱水、煎制均匀度下降。"""
    def run(symbol, params, key="pork"):
        ctx, st = _ctx(key, symbol, params)
        get_operator(symbol)(ctx)
        return st

    high = run("StirFry_high", {"temp_c": 190.0, "duration_s": 60.0}, "green_pepper")
    slide = run("StirFry_slide", {"temp_c": 150.0, "duration_s": 60.0})
    dry = run("StirFry_dry", {"temp_c": 175.0, "duration_s": 180.0}, "green_bean")
    pan = run("PanFry", {"temp_c": 180.0, "duration_s": 120.0}, "tofu")
    assert high.flavor.get("maillard") > slide.flavor.get("maillard")
    assert slide.water > 0.60
    assert dry.water < 0.40
    assert pan.color_uniformity < 0.80
    double = run("DoubleFry", {"t1_c": 165.0, "t1_s": 90.0, "t2_c": 195.0, "t2_s": 35.0})
    assert double.texture.hardness > load_ingredients()["pork"].initial.texture.hardness


def test_seasoning_and_finish():
    ctx, st = _ctx("tofu", "Aromatics", {"kinds": ["garlic", "scallion"], "temp_c": 165.0, "duration_s": 12.0})
    get_operator("Aromatics")(ctx)
    assert st.flavor.get("aromatic") > 0.2

    ctx, st = _ctx("tofu", "Sauce", {"kind": "duojiao", "ratio": {"duojiao": 0.55}})
    get_operator("Sauce")(ctx)
    assert st.flavor.get("spicy") > 0.3 and st.water > load_ingredients()["tofu"].initial.water

    ctx, st = _ctx("tofu", "Finish", {"kind": "scallion"})
    get_operator("Finish")(ctx)
    assert st.flavor.get("volatile") > 0.2

    ctx, st = _ctx("tofu", "Thicken", {"starch_pct": 1.0, "temp_c": 100.0})
    ctx.system_water = 0.5
    get_operator("Thicken")(ctx)
    assert st.gloss > load_ingredients()["tofu"].initial.gloss
    ctx.system_water = 0.05
    with pytest.raises(OperatorError):
        get_operator("Thicken")(ctx)

    ctx, st = _ctx("tofu", "OilFinish", {"oil_type": "sesame", "amount": 0.18})
    get_operator("OilFinish")(ctx)
    assert st.gloss > load_ingredients()["tofu"].initial.gloss


def test_param_validation():
    with pytest.raises(OperatorError):
        get_operator("Slice")(OperatorContext({"tofu": load_ingredients()["tofu"].instantiate()}, ["tofu"], {"thickness_mm": -1.0}))
    with pytest.raises(OperatorError):
        get_operator("Marinate")(OperatorContext({"tofu": load_ingredients()["tofu"].instantiate()}, ["tofu"], {"salt_pct": 1.0, "starch_pct": 2.0, "time_min": 5.0}))
    with pytest.raises(OperatorError):
        get_operator("DoubleFry")(OperatorContext({"pork": load_ingredients()["pork"].instantiate()}, ["pork"], {"t1_c": 200.0, "t1_s": 90.0, "t2_c": 180.0, "t2_s": 30.0}))
