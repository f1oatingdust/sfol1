"""评分通道、归因与新颖度测试。"""

from sfol.scoring import compute_novelty, evaluate_recipe, explain_report, score_aggregate
from sfol.state import LAB, load_templates

KEYS = ["tofu", "pork", "duojiao"]
CALLS = [
    {"symbol": "Aromatics", "ingredients": [], "params": {"kinds": ["garlic"], "temp_c": 165.0, "duration_s": 12.0}},
    {"symbol": "Slice", "ingredients": ["tofu"], "params": {"thickness_mm": 10.0}},
    {"symbol": "PanFry", "ingredients": ["tofu"], "params": {"temp_c": 180.0, "duration_s": 120.0}},
    {"symbol": "Slice", "ingredients": ["pork"], "params": {"thickness_mm": 3.0}},
    {"symbol": "Marinate", "ingredients": ["pork"], "params": {"salt_pct": 0.5, "starch_pct": 2.0, "time_min": 5.0}},
    {"symbol": "StirFry_slide", "ingredients": ["pork"], "params": {"temp_c": 150.0, "duration_s": 60.0}},
    {"symbol": "Sauce", "ingredients": [], "params": {"kind": "duojiao", "ratio": {"duojiao": 0.55, "sugar": 0.12}}},
    {"symbol": "Thicken", "ingredients": [], "params": {"starch_pct": 1.0}},
    {"symbol": "Finish", "ingredients": [], "params": {"kind": "scallion"}},
]


def test_channels_bounded_and_structured():
    report, result = evaluate_recipe("剁椒滑肉豆腐", KEYS, CALLS, "duojiao", check_feasibility=True)
    assert report.violations == []
    assert all(0 <= v <= 100 for v in report.channels.values())
    assert 0 <= report.novelty <= 1
    assert 0 <= report.total <= 120  # 含新颖度加成
    assert len(result.traces) == len(CALLS)
    assert len(report.attribution) >= 5
    assert "总分" in explain_report(report)


def test_color_score_monotonic_with_delta_e():
    tpl = load_templates()["duojiao"]
    agg = {"color": LAB(58, 18, 18), "flavor": __import__("sfol.state", fromlist=["FlavorVector"]).FlavorVector(),
           "uniformity": 0.9, "gloss": tpl.target_gloss, "water": 0.6, "done": 0.6}
    exact = score_aggregate(agg, tpl, True, True)
    agg["color"] = LAB(20, -30, -20)
    far = score_aggregate(agg, tpl, True, True)
    assert exact.color > far.color + 40


def test_finish_and_off_flavor_penalty():
    tpl = load_templates()["duojiao"]
    from sfol.state import FlavorVector
    fv = FlavorVector()
    fv.add(aromatic=0.6, maillard=0.3, fermented=0.5, volatile=0.5)
    agg = {"color": LAB(58, 18, 18), "flavor": fv, "uniformity": 0.9, "gloss": 0.55, "water": 0.6, "done": 0.6}
    with_finish = score_aggregate(agg, tpl, True, True)
    without_finish = score_aggregate(agg, tpl, False, True)
    assert with_finish.aroma > without_finish.aroma
    fv.add(burnt=0.8)
    burnt_score = score_aggregate(agg, tpl, True, True)
    assert burnt_score.aroma < with_finish.aroma


def test_novelty_distinguishes_seed_and_new_combination():
    from sfol.state import load_recipes
    seed = load_recipes()["green_pepper_egg"]
    sim = compute_novelty(seed.calls, seed.ingredients, exclude_id=None)
    novel = compute_novelty(CALLS, KEYS, exclude_id=None)
    assert 0 <= sim < novel <= 1
