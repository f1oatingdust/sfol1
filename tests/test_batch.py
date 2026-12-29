import random
from sfol.generation import _sample_c, _sample_prep
from sfol.constraints import check_constraints
from sfol.projection import project_recipe
from sfol.state import load_ingredients


def test_forms_and_mutation_guard():
    for key in ["shrimp", "clam", "broccoli", "spinach", "egg", "pork_mince"]:
        for seed in range(10):
            assert all(c["symbol"] not in ("Slice", "Dice")
                       for c in _sample_prep(key, random.Random(seed)))
    for op in ("Dust", "Blanch", "DoubleFry", "Slice"):
        errors = check_constraints(["egg"], [{"symbol": op}], "duojiao")
        assert any("形态冲突" in e for e in errors)


def test_cut_affects_sampling():
    def sample(op, param, value):
        prep = [dict(symbol=op, params={param: value}, ingredients=["pork"])]
        return _sample_c("PanFry", ["pork"], load_ingredients(), random.Random(7), prep)["params"]["duration_s"]
    assert sample("Dice", "size_mm", 12) > sample("Slice", "thickness_mm", 3)


def test_partial_return_and_double_fry():
    calls = [
        dict(symbol="PanFry", ingredients=["tofu", "pork"]),
        dict(symbol="DoubleFry", ingredients=["pork"], params={"t1_s": 70, "t2_s": 24}),
        dict(symbol="StirFry_high", ingredients=["tofu", "pork"]),
        dict(symbol="Sauce")]
    result = project_recipe("test", ["tofu", "pork"], calls)
    assert [(e["step"], e["ingredient"], e["wait_s"]) for e in result["batch_events"]] == [
        (1, "tofu", 0), (3, "tofu", 94), (3, "pork", 0)]
    assert "盛出" in result["steps"][0]["text"]
    assert "94 秒" in result["steps"][2]["text"]


def test_return_before_sauce():
    calls = [dict(symbol="PanFry", ingredients=[k]) for k in ("shrimp", "broccoli")]
    plan = project_recipe("test", ["shrimp", "broccoli"], calls + [dict(symbol="Sauce")])
    assert plan["batch_events"][-1]["wait_s"] == 120
    assert "回锅" in plan["steps"][-1]["text"]
