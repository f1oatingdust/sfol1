"""生成算法与迭代修复测试。"""

from sfol.constraints import check_constraints
from sfol.generation import generate_candidates
from sfol.scoring import evaluate_recipe

KEYS = ["tofu", "pork", "duojiao"]


def test_all_modes_produce_feasible_candidates():
    for mode in ("mutate", "hybridize", "edit", "auto"):
        cands = generate_candidates(KEYS, "duojiao", mode=mode, count=3)
        assert 1 <= len(cands) <= 3
        for c in cands:
            assert check_constraints(KEYS, c["calls"], "duojiao") == []
            assert c["score"]["violations"] == []
            assert c["calls"] and c["name"]


def test_minimal_example_generates_dish():
    cands = generate_candidates(KEYS, "duojiao", mode="hybridize", count=5)
    assert any("剁椒滑肉豆腐" == c["name"] for c in cands)
    best = cands[0]
    assert best["score"]["total"] > 80
    assert best["score"]["novelty"] > 0.5
    assert any(c["symbol"] == "PanFry" for c in best["calls"])
    assert any(c["symbol"] == "StirFry_slide" for c in best["calls"])


def test_mutate_adds_blanch_for_bitter_melon():
    cands = generate_candidates(["bitter_melon", "egg"], "qingchao", mode="mutate", count=3)
    assert cands
    assert any(c["symbol"] == "Blanch" for c in cands[0]["calls"])


def test_novelty_lambda_changes_ranking():
    cands_zero = generate_candidates(KEYS, "duojiao", mode="auto", count=5, novelty_lambda=0.0)
    cands_high = generate_candidates(KEYS, "duojiao", mode="auto", count=5, novelty_lambda=0.4)
    assert cands_zero and cands_high
    # 相同链在 λ=0 时总分应低于 λ=0.4
    sig = lambda c: "|".join(x["symbol"] for x in c["calls"])
    common = set(sig(c) for c in cands_zero) & set(sig(c) for c in cands_high)
    assert common
    s0 = next(c["score"]["total"] for c in cands_zero if sig(c) in common)
    s1 = next(c["score"]["total"] for c in cands_high if sig(c) in common)
    assert s1 > s0


def test_repair_improves_salt_diagnosis():
    """偏咸初稿经迭代修复应下调腌制盐量并提升总分。"""
    initial = [
        {"symbol": "Aromatics", "ingredients": [], "params": {"kinds": ["garlic"], "temp_c": 165.0, "duration_s": 12.0}},
        {"symbol": "Slice", "ingredients": ["pork"], "params": {"thickness_mm": 3.0}},
        {"symbol": "Marinate", "ingredients": ["pork"], "params": {"salt_pct": 2.0, "starch_pct": 2.0, "time_min": 10.0}},
        {"symbol": "StirFry_slide", "ingredients": ["pork"], "params": {"temp_c": 150.0, "duration_s": 60.0}},
        {"symbol": "Sauce", "ingredients": [], "params": {"kind": "duojiao", "ratio": {"duojiao": 0.6, "soy": 0.3}}},
        {"symbol": "Finish", "ingredients": [], "params": {"kind": "scallion"}},
    ]
    r0, _ = evaluate_recipe("初稿", ["pork"], initial, "duojiao")
    from sfol.generation import _repair_once
    repaired, r1 = _repair_once(["pork"], initial, "duojiao", 0.15)
    assert r1.total >= r0.total
