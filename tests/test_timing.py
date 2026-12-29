import pytest
from sfol.engine import execute_chain
from sfol.timing import solve_chain
from sfol.projection import project_recipe


def single(shape="slice", mm=6, mode="StirFry_high", **kw):
    prep = dict(symbol="Dice", params=dict(size_mm=mm)) if shape == "dice" else dict(
        symbol="Slice", params=dict(thickness_mm=mm, shape=shape))
    original = [prep, dict(symbol=mode)]
    solved = solve_chain(["potato"], original, **kw)
    assert "params" not in original[1]
    return solved


def seconds(*a, **kw):
    return single(*a, **kw)[1]["stages"][0]["seconds"]


def test_shape_and_load():
    assert seconds("slice") > seconds("strip") > seconds("dice")
    assert seconds(mm=10) > seconds(mm=4)
    assert seconds(masses={"potato": 500}) > seconds(masses={"potato": 100})
    assert seconds(power_w=900) > seconds(power_w=2500)
    assert seconds(mode="PanFry") != seconds()
    calls, _ = single("strip")
    assert "长条" in project_recipe("试验", ["potato"], calls)["text"]


def test_limits():
    assert single(max_s=1) is None
    assert solve_chain(["pork", "potato"], [dict(symbol="PanFry", ingredients=["potato"])]) is None
    with pytest.raises(ValueError):
        single(power_w=0)


def test_integrator_replay():
    for method in ["PanFry", "StirFry_high", "StirFry_slide", "StirFry_dry", "DoubleFry"]:
        calls, trace = single(mode=method)
        result = execute_chain(["potato"], calls, strict=True)
        assert result.final_states["potato"].done >= trace["targets"]["potato"]
        assert result.final_states["potato"].done == pytest.approx(trace["stages"][-1]["done"]["potato"], abs=.0001)


def test_api_solver():
    from sfol.api import generate, GenerateRequest
    data = generate(GenerateRequest(core_ingredients=["shrimp","broccoli"], template="qingchao",
                                    solve_time=True, seed=17, count=1))
    assert data["candidates"][0]["timing"]["targets"]["shrimp"] == .82
