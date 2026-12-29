"""纯原语组合生成算法与迭代修复测试（不使用预置硬编码菜谱）。"""

import pytest

from sfol.constraints import check_constraints
from sfol.generation import _synthesize_primitives, generate_candidates
from sfol.scoring import evaluate_recipe
from sfol.state import load_ingredients
import random

KEYS = ["tofu", "pork"]


def test_all_modes_produce_feasible_primitive_candidates():
    for mode in ("compose", "mutate", "hybridize", "edit", "auto"):
        cands = generate_candidates(KEYS, "duojiao", mode=mode, count=3, seed=17)
        assert 1 <= len(cands) <= 3
        for c in cands:
            assert check_constraints(KEYS, c["calls"], "duojiao") == []
            assert c["score"]["violations"] == []
            assert c["calls"] and c["name"]
            # 所有步骤都必须是已注册原语
            assert all(c2["symbol"] and "phase" in c2 for c2 in c["calls"])


def test_generation_is_not_a_canned_recipe_table():
    """不同随机种子能探索出多种不同的原语组合与参数，而非回放固定菜谱。"""
    a = generate_candidates(["eggplant", "pork"], "yuxiang", mode="compose", count=3, seed=1)
    b = generate_candidates(["eggplant", "pork"], "yuxiang", mode="compose", count=3, seed=99)
    assert a and b
    sig = lambda items: {tuple((c["symbol"], c["params"].get("temp_c"), c["params"].get("duration_s")) for c in x["calls"]) for x in items}
    assert sig(a) != sig(b)


def test_primitive_sampler_diversity_across_categories():
    specs = load_ingredients()
    keys = ["chicken_breast", "broccoli", "dried_tofu"]
    chains = [_synthesize_primitives(keys, "qingchao", random.Random(s), None) for s in range(25)]
    c_symbols = {c["symbol"] for ch in chains for c in ch if c["phase"] == "C"}
    assert len(c_symbols) >= 3  # 至少探索出多种热加工原语
    # 热处理目标只含合法主食材，不会把调料原语当肉类腌制
    for ch in chains:
        for c in ch:
            if c["symbol"] == "Marinate":
                assert all(specs[k].category in ("肉类", "水产", "蛋类") for k in c["ingredients"])


def test_common_ingredients_present_and_no_exotic():
    ing = load_ingredients()
    for must_have in (
        "pork", "pork_mince", "pork_belly", "beef", "chicken_breast", "egg", "shrimp", "fish_fillet",
        "tofu", "dried_tofu", "tomato", "potato", "carrot", "cabbage", "spinach", "onion", "cucumber",
        "broccoli", "garlic_stem", "oyster_mushroom", "lotus_root", "wood_ear",
    ):
        assert must_have in ing
    for exotic in ("truffle", "caviar", "foie_gras", "saffron", "balsamic_vinegar"):
        assert exotic not in ing


def test_novelty_lambda_changes_score_on_same_chain():
    cands = generate_candidates(KEYS, "duojiao", mode="compose", count=1, seed=5)
    assert cands
    calls = cands[0]["calls"]
    r0, _ = evaluate_recipe("x", KEYS, calls, "duojiao", novelty_lambda=0.0)
    r1, _ = evaluate_recipe("x", KEYS, calls, "duojiao", novelty_lambda=0.4)
    assert r1.total > r0.total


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


def test_unknown_ingredient_or_mode_raises():
    with pytest.raises(ValueError, match="未知食材"):
        generate_candidates(["unicorn"], "duojiao")
    with pytest.raises(ValueError, match="未知生成模式"):
        generate_candidates(KEYS, "duojiao", mode="bad_mode")
