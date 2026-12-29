"""v0.2 待补模块测试：实测库、标定拟合、味型标准、个体化营养约束与 API。"""

import pytest
from fastapi.testclient import TestClient

from sfol.api import app
from sfol.assays import (
    anchored_initial_state,
    assay_summary,
    clear_assay_overrides,
    import_assays,
    load_assays,
    validate_ingredients_against_assays,
)
from sfol.calibration import (
    active_profile_name,
    calibration_summary,
    fit_thermal_profile,
    get_profile,
    list_profiles,
    reset_profiles,
    set_active_profile,
)
from sfol.engine import execute_chain
from sfol.generation import generate_candidates
from sfol.nutrition import NutritionProfile, estimate_nutrition, nutrition_penalty, resolve_weights
from sfol.operators.thermal import integrate_thermal
from sfol.scoring import evaluate_recipe
from sfol.state import FlavorVector, load_ingredients, load_templates
from sfol.standards import (
    check_ratio_deviation,
    check_sensory_deviation,
    get_standard,
    load_standards,
    standard_sauce_ratio,
    standards_summary,
)

client = TestClient(app)

CALLS = [
    {"symbol": "Aromatics", "ingredients": [], "params": {"kinds": ["garlic"], "temp_c": 165.0, "duration_s": 12.0}},
    {"symbol": "Slice", "ingredients": ["tofu"], "params": {"thickness_mm": 10.0}},
    {"symbol": "PanFry", "ingredients": ["tofu"], "params": {"temp_c": 180.0, "duration_s": 120.0}},
    {"symbol": "Sauce", "ingredients": [], "params": {"kind": "duojiao", "ratio": {"duojiao": 0.55, "soy": 0.10, "sugar": 0.12}}},
    {"symbol": "Finish", "ingredients": [], "params": {"kind": "scallion"}},
]


@pytest.fixture(autouse=True)
def _reset_v02_state():
    yield
    reset_profiles()
    clear_assay_overrides()


# ---------- 1. 食材状态实测/文献库 ----------

def test_assays_cover_all_ingredients_with_provenance():
    assays = load_assays()
    specs = load_ingredients()
    assert set(assays) == set(specs)
    assert all(a.reference and a.source_type in ("literature", "estimated", "measured") for a in assays.values())
    assert all(a.protein_g >= 0 and a.fat_g >= 0 and a.sodium_mg >= 0 for a in assays.values())
    assert assays["duojiao"].source_type == "estimated"  # 不伪装成实测
    assert assays["duojiao"].sodium_mg > 2000
    validation = validate_ingredients_against_assays()
    assert validation["within_range"] == len(specs)
    assert validation["outside_range"] == []
    assert assay_summary()["validation"]["coverage"] == 1.0


def test_assay_anchors_initial_water_and_import():
    st = anchored_initial_state("tofu")
    assert abs(st.water * 100 - load_assays()["tofu"].moisture_pct) < 1e-9
    import_assays({"tofu": {"source_type": "measured", "reference": "批次 A-20261229",
                            "batch_id": "A-20261229", "moisture_pct": 82.0, "sodium_mg": 12.0}})
    assert load_assays()["tofu"].source_type == "measured"
    assert abs(anchored_initial_state("tofu").water - 0.82) < 1e-9
    result = execute_chain(["tofu"], CALLS, use_assays=True)
    assert result.final_states["tofu"].water < 0.82
    # 阴性对照：导入未标记来源的记录必须报错
    with pytest.raises(ValueError, match="reference"):
        import_assays({"pork": {"source_type": "measured", "reference": "", "moisture_pct": 70.0}})
    with pytest.raises(ValueError, match="未知食材"):
        import_assays({"unicorn": {"source_type": "measured", "reference": "x", "moisture_pct": 70.0}})


# ---------- 2. 算子参数标定 ----------

def test_profiles_switch_changes_thermal_kinetics():
    assert active_profile_name() == "v0.1_baseline"
    assert "v0.2_sensitivity" in list_profiles()
    base_st = load_ingredients()["pork"].instantiate()
    base_st.thickness_mm = 8.0
    base_d = integrate_thermal(base_st, 200.0, 20.0, "high")["maillard"]
    set_active_profile("v0.2_sensitivity")
    sens_st = load_ingredients()["pork"].instantiate()
    sens_st.thickness_mm = 8.0
    sens_d = integrate_thermal(sens_st, 200.0, 20.0, "high")["maillard"]
    assert sens_d > base_d  # 表面有效温度 >160°C 时 Q10 2.25 使美拉德更强
    assert get_profile("v0.2_sensitivity").source_type == "sensitivity_scenario"


def test_fit_thermal_profile_recovers_k0_and_q10():
    """以 1.5 倍 k0 的合成观测拟合，应反解出 k0≈0.0048、Q10≈2.0 且 R²≈1。"""
    samples = []
    for temp in (160.0, 175.0, 190.0):
        st = load_ingredients()["pork"].instantiate()
        st.thickness_mm = 8.0
        st.surface_oil = 0.0
        d = integrate_thermal(st, temp, 40.0, "high")
        samples.append({
            "mode": "high", "temp_c": temp, "duration_s": 40.0, "thickness_mm": 8.0,
            "water": 0.72, "surface_oil": 0.0, "initial_done": 0.0,
            "observed_maillard": d["maillard"] * 1.5,
            "observed_water_loss": -d["water"],
        })
    prof, metrics = fit_thermal_profile(samples, "lab_batch_01", reference="单元测试合成观测")
    assert prof.name == "lab_batch_01" and prof.source_type == "fitted_observation"
    assert abs(metrics["maillard_fit"]["k0"] - 0.0032 * 1.5) < 0.0003
    assert abs(metrics["maillard_fit"]["q10"] - 2.0) < 0.05
    assert metrics["maillard_fit"]["r2"] > 0.99
    assert "maillard.k0/maillard.q10" in metrics["fitted"]
    # 激活后预测值与目标观测相对误差 < 5%
    set_active_profile("lab_batch_01")
    st = load_ingredients()["pork"].instantiate()
    st.thickness_mm = 8.0
    st.surface_oil = 0.0
    pred = integrate_thermal(st, 170.0, 40.0, "high")["maillard"]
    set_active_profile("v0.1_baseline")
    ref_st = load_ingredients()["pork"].instantiate()
    ref_st.thickness_mm = 8.0
    ref_st.surface_oil = 0.0
    expected = integrate_thermal(ref_st, 170.0, 40.0, "high")["maillard"] * 1.5
    assert abs(pred - expected) / expected < 0.05


def test_fit_rejects_insufficient_or_empty_samples():
    with pytest.raises(ValueError, match="至少需要 2 个"):
        fit_thermal_profile([{"mode": "high", "temp_c": 170.0, "duration_s": 40.0}], "bad")
    with pytest.raises(ValueError, match="可拟合的观测量"):
        fit_thermal_profile(
            [{"mode": "high", "temp_c": 170.0, "duration_s": 40.0}, {"mode": "high", "temp_c": 180.0, "duration_s": 40.0}],
            "bad",
        )


# ---------- 3. 味型比例标准 ----------

def test_standards_cover_all_templates_and_match_hints():
    summary = standards_summary()
    assert summary["covers_all_templates"] and summary["count"] == len(load_templates())
    for key, tpl in load_templates().items():
        assert standard_sauce_ratio(key) == tpl.sauce_hint["ratio"]
        assert get_standard(key).standard_status == "draft_reference"


def test_ratio_deviation_positive_and_negative():
    assert check_ratio_deviation("duojiao", standard_sauce_ratio("duojiao"))["within_tolerance"]
    bad = check_ratio_deviation("duojiao", {"duojiao": 0.95, "soy": 0.60})
    assert not bad["within_tolerance"]
    assert bad["max_deviation"] > 0.25
    assert any("soy" in s or "duojiao" in s for s in bad["suggestions"])
    fv = FlavorVector.from_dict({"salty": 0.95, "spicy": 0.9})
    assert not check_sensory_deviation("qingchao", fv)["within_ranges"]


# ---------- 4. 个体化权重与低钠/低脂 ----------

def test_nutrition_profile_weights_and_limits():
    assert resolve_weights("duojiao", None) == load_templates()["duojiao"].weights
    w = resolve_weights("duojiao", NutritionProfile(emphasize=("aroma",)))
    assert w[1] > load_templates()["duojiao"].weights[1]
    assert abs(sum(w) - 1.0) < 1e-9
    p = NutritionProfile(diet="low_sodium", sodium_limit_mg=600.0)
    assert p.effective_limits()["sodium_limit_mg"] == 600.0
    report = estimate_nutrition(["tofu", "pork", "duojiao"], CALLS, p)
    assert report.sodium_mg > 600 and not report.compliant
    assert nutrition_penalty(report, p) > 0
    assert nutrition_penalty(report, NutritionProfile(diet="low_sodium", strict_nutrition=True)) == 0.0


def test_low_sodium_and_low_fat_strict_generation():
    keys, tpl = ["bok_choy", "egg"], "qingchao"
    profile = {"diet": "low_sodium", "strict_nutrition": True}
    cands = generate_candidates(keys, tpl, mode="auto", count=3, profile=profile)
    assert cands and all(c["score"]["nutrition"]["compliant"] for c in cands)
    assert all(c["score"]["nutrition"]["sodium_mg"] <= 600 for c in cands)
    fat_profile = {"diet": "low_fat", "strict_nutrition": True}
    fat_cands = generate_candidates(keys, tpl, mode="auto", count=3, profile=fat_profile)
    assert fat_cands and all(c["score"]["nutrition"]["compliant"] for c in fat_cands)
    assert all(c["score"]["nutrition"]["fat_g"] <= 16 for c in fat_cands)
    # 阴性对照：极严钠上限 50mg 下严格模式不产出伪装可行候选
    assert generate_candidates(keys, tpl, mode="auto", count=3,
                               profile={"diet": "low_sodium", "sodium_limit_mg": 50.0, "strict_nutrition": True}) == []


def test_evaluate_with_profile_reports_nutrition_and_diagnosis():
    report, _ = evaluate_recipe("低钠测试", ["tofu", "pork", "duojiao"], CALLS, "duojiao",
                                profile={"diet": "low_sodium", "strict_nutrition": False}, check_feasibility=True)
    d = report.as_dict()
    assert "nutrition" in d and "profile" in d
    assert d["nutrition"]["sodium_mg"] > 600
    assert not d["nutrition"]["compliant"]
    assert any("营养·低钠" in x for x in d["diagnosis"])
    with pytest.raises(ValueError, match="未知饮食模式"):
        NutritionProfile.from_dict({"diet": "no_such_diet"})


# ---------- 5. API v0.2 ----------

def test_v02_catalog_endpoints():
    h = client.get("/api/health").json()
    assert h["version"] == "0.2.0" and h["operators"] == 20 and h["assays"] == len(load_ingredients()) and h["assays"] >= 60 and h["standards"] == 7
    a = client.get("/api/assays").json()
    assert a["summary"]["validation"]["within_range"] == len(load_ingredients())
    assert "tofu" in a["items"] and a["items"]["tofu"]["reference"]
    c = client.get("/api/calibration").json()
    assert c["active"] == "v0.1_baseline" and "v0.2_sensitivity" in c["profiles"]
    assert client.get("/api/standards").json()["covers_all_templates"] is True
    assert "low_sodium" in client.get("/api/profile/defaults").json()["diets"]


def test_v02_api_evaluate_generate_and_calibration_select():
    r = client.post("/api/evaluate", json={
        "name": "营养评估", "ingredients": ["bok_choy", "egg"], "calls": CALLS, "template": "qingchao",
        "profile": {"diet": "low_sodium"}, "use_assays": True,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["report"]["nutrition"]["sodium_mg"] > 0
    assert body["calibration"] == "v0.1_baseline"
    sel = client.post("/api/calibration/select", json={"profile": "v0.2_sensitivity"})
    assert sel.status_code == 200 and sel.json()["active"] == "v0.2_sensitivity"
    assert client.post("/api/calibration/select", json={"profile": "not_exist"}).status_code == 400
    g = client.post("/api/generate", json={
        "core_ingredients": ["bok_choy", "egg"], "template": "qingchao",
        "profile": {"diet": "low_sodium", "strict_nutrition": True},
    })
    assert g.status_code == 200 and g.json()["count"] >= 1
    assert all(c["score"]["nutrition"]["compliant"] for c in g.json()["candidates"])


def test_v02_api_fit_and_assay_import_negative_controls():
    samples = []
    for temp in (160.0, 175.0, 190.0):
        st = load_ingredients()["pork"].instantiate()
        st.thickness_mm = 8.0
        st.surface_oil = 0.0
        d = integrate_thermal(st, temp, 40.0, "high")
        samples.append({"mode": "high", "temp_c": temp, "duration_s": 40.0, "thickness_mm": 8.0,
                        "water": 0.72, "surface_oil": 0.0, "observed_maillard": d["maillard"] * 1.2})
    r = client.post("/api/calibration/fit", json={"name": "api_lab", "samples": samples, "activate": True})
    assert r.status_code == 200
    assert r.json()["metrics"]["maillard_fit"]["r2"] > 0.99
    assert client.get("/api/health").json()["calibration"] == "api_lab"
    assert client.post("/api/calibration/fit", json={"name": "bad", "samples": [{"mode": "high"}]}).status_code == 422
    imp = client.post("/api/assays/import", json={"items": {
        "tofu": {"source_type": "measured", "reference": "批次 X", "moisture_pct": 84.0}
    }})
    assert imp.status_code == 200 and imp.json()["summary"]["overrides"] == 1
    bad = client.post("/api/assays/import", json={"items": {
        "unicorn": {"source_type": "measured", "reference": "批次 X", "moisture_pct": 84.0}
    }})
    assert bad.status_code == 400 and "未知食材" in bad.json()["detail"]
