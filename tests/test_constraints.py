"""三条硬约束剪枝：每条均含阴性对照与阳性样本。"""

from sfol.constraints import check_constraints, is_feasible
from sfol.generation import generate_candidates

BASE = [
    {"symbol": "Aromatics", "ingredients": [], "params": {"kinds": ["garlic"], "temp_c": 165.0}},
    {"symbol": "Slice", "ingredients": ["tofu"], "params": {"thickness_mm": 10.0}},
    {"symbol": "PanFry", "ingredients": ["tofu"], "params": {"temp_c": 180.0, "duration_s": 120.0}},
    {"symbol": "Sauce", "ingredients": [], "params": {"kind": "duojiao", "ratio": {"duojiao": 0.6}}},
    {"symbol": "Thicken", "ingredients": [], "params": {"starch_pct": 1.0}},
    {"symbol": "Finish", "ingredients": [], "params": {"kind": "scallion"}},
]


def test_primitive_generated_chains_feasible():
    for r in generate_candidates(["tofu", "pork"], "duojiao", count=3, seed=21):
        assert is_feasible(r["ingredients"], r["calls"], r["template"]), r["name"]


def test_positive_base_feasible():
    assert check_constraints(["tofu"], BASE, "duojiao") == []


def test_thermal_violation():
    """阴性对照：焦香目标 + 滑炒必须报 FAIL。"""
    bad = [
        {"symbol": "Aromatics", "ingredients": [], "params": {"kinds": ["garlic"], "temp_c": 165.0}},
        {"symbol": "Slice", "ingredients": ["pork"], "params": {"thickness_mm": 3.0}},
        {"symbol": "StirFry_slide", "ingredients": ["pork"], "params": {"temp_c": 150.0, "duration_s": 60.0}},
        {"symbol": "Sauce", "ingredients": [], "params": {"kind": "gongbao", "ratio": {}}},
    ]
    v = check_constraints(["pork"], bad, "gongbao")
    assert any("热力学冲突" in x and "StirFry_slide" in x for x in v)


def test_water_violation():
    """阴性对照：干煸到极低水分后勾芡必须报 FAIL。"""
    bad = [
        {"symbol": "Aromatics", "ingredients": [], "params": {"kinds": ["garlic"], "temp_c": 165.0}},
        {"symbol": "StirFry_dry", "ingredients": ["green_bean"], "params": {"temp_c": 220.0, "duration_s": 600.0}},
        {"symbol": "Sauce", "ingredients": [], "params": {"kind": "mala", "ratio": {}}},
        {"symbol": "Thicken", "ingredients": [], "params": {"starch_pct": 1.0}},
    ]
    v = check_constraints(["green_bean"], bad, "mala")
    assert any("水分冲突" in x for x in v)


def test_ordering_violations():
    """阴性对照：Aromatics 晚于 C、Finish 早于 Thicken 均须报 FAIL。"""
    bad = [dict(c) for c in BASE]
    bad[0], bad[2] = bad[2], bad[0]
    bad[4], bad[5] = bad[5], bad[4]
    v = check_constraints(["tofu"], bad, "duojiao")
    assert any("Aromatics（炝锅）必须" in x for x in v)
    assert any("Thicken 必须早于 Finish" in x for x in v)


def test_unknown_symbol_and_ingredient():
    bad = [{"symbol": "Teleport", "ingredients": ["unicorn"], "params": {}}]
    v = check_constraints(["unicorn"], bad, "duojiao")
    assert any("未知食材" in x for x in v)
    assert any("非法" in x for x in v)
