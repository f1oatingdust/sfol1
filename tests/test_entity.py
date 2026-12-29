"""Independent contract checks for compact ingredient batches."""

from math import fsum

import pytest
from fastapi.testclient import TestClient

from sfol.api import app
from sfol.assays import load_assays
from sfol.engine import execute_chain
from sfol.timing import solve_chain


@pytest.mark.parametrize("cut,params,shape,axes", [
    ("Slice", {"thickness_mm": 6}, "slice", (1, 6, 8)),
    ("Slice", {"shape": "strip", "thickness_mm": 6}, "strip", (1, 1, 8)),
    ("Dice", {"size_mm": 6}, "dice", (1, 1, 1)),
])
def test_entity_batch(cut, params, shape, axes):
    mass = 173.125
    result = execute_chain(["potato"], [dict(symbol=cut, params=params)],
                           masses={"potato": mass}, strict=True)
    entity = result.entities["potato"]
    initial = result.traces[0].before["potato"]["entity"]
    final = result.traces[0].after["potato"]["entity"]
    assert initial["shape"] == "whole" and initial["area_factor"] == 2
    assert entity.shape == final["shape"] == shape
    assert entity.area_factor == pytest.approx(sum(1 / axis for axis in axes))
    assert tuple(final["dimensions_mm"]) == tuple(6 * axis for axis in axes)
    assert final["source_key"] == "potato"
    assert final["mass_g"] == initial["mass_g"] == entity.mass_g == mass
    assert fsum(p.mass_g for p in entity.iter_pieces()) == pytest.approx(mass)
    assert final["piece_count"] > 1
    assert sum(1 for _ in entity.iter_pieces()) == final["piece_count"]
    last = entity.piece(final["piece_count"] - 1)
    assert last.index == final["piece_count"] - 1 and last.source_key == "potato"
    assert last.state is entity.state is result.final_states["potato"]
    assert last.assay is entity.assay is load_assays()["potato"]


def test_recut_targeting_and_isolation():
    calls = [
        dict(symbol="Slice", ingredients=[], params={"thickness_mm": 8}),
        dict(symbol="Dice", ingredients=["potato"], params={"size_mm": 4}),
    ]
    result = execute_chain(["potato", "tofu"], calls, strict=True)
    first, second = result.traces
    assert first.after == second.before
    assert first.after["potato"]["entity"]["shape"] == "slice"
    assert second.after["potato"]["entity"]["shape"] == "dice"
    assert second.after["tofu"] == first.after["tofu"]
    other = execute_chain(["potato"], [], strict=True)
    assert other.entities["potato"].shape == "whole"
    assert other.final_states["potato"] is not result.final_states["potato"]
    result.entities["potato"].state.water = 0
    assert second.after["potato"]["water"] > 0
    assert other.final_states["potato"].water > 0


@pytest.mark.parametrize("mass", [0, -1, 10001, float("inf"), float("nan")])
def test_invalid_mass(mass):
    with pytest.raises(ValueError):
        execute_chain(["potato"], [], masses={"potato": mass})


@pytest.mark.parametrize("call", [
    {"symbol": "Slice", "params": {"shape": "banana"}},
    {"symbol": "NoSuchOperator"},
    # The first target has already been heated when the second raises.
    {"symbol": "PanFry", "params": {"duration_s": 5, "time_factors": {"tofu": 0}}},
])
def test_rejected_operation_has_no_partial_effects(call):
    keys = ["potato", "tofu"]
    expected = execute_chain(keys, []).final_state_dict()
    result = execute_chain(keys, [call])
    trace, = result.traces
    assert trace.skipped and result.violations
    assert trace.before == trace.after == result.final_state_dict() == expected
    for key in keys:
        assert result.entities[key].state is result.final_states[key]
    with pytest.raises(ValueError):
        execute_chain(keys, [call], strict=True)


def test_api_keeps_entity_snapshot():
    response = TestClient(app).post("/api/evaluate", json={
        "ingredients": ["potato"], "template": "qingchao",
        "calls": [{"symbol": "Slice", "ingredients": ["potato"],
                   "params": {"shape": "strip", "thickness_mm": 5}}],
    })
    assert response.status_code == 200
    data = response.json()
    entity = data["final_states"]["potato"]["entity"]
    assert entity == data["traces"][0]["after"]["potato"]["entity"]
    assert entity["shape"] == "strip"
    a = load_assays()["potato"]
    assert entity["mass_g"] == a.serving_g
    assert (entity["protein_g"], entity["fat_g"]) == (a.protein_g, a.fat_g)


def test_timing_uses_latest_geometry():
    heat = {"symbol": "PanFry"}
    recut = {"symbol": "Dice", "params": {"size_mm": 6}}
    sliced = {"symbol": "Slice", "params": {"thickness_mm": 8}}
    solved = solve_chain(["potato"], [sliced, recut, heat], masses={"potato": 200})
    assert solved
    calls, timing = solved
    replay = execute_chain(["potato"], calls, masses={"potato": 200}, strict=True)
    assert replay.entities["potato"].shape == "dice"
    assert replay.entities["potato"].mass_g == 200
    assert replay.final_states["potato"].done >= timing["targets"]["potato"]


def test_evaluate_mass_reaches_entity_and_marinade_nutrition():
    client = TestClient(app)
    payload = {
        "ingredients": ["pork"], "masses": {"pork": 200},
        "profile": {"diet": "low_sodium"},
        "calls": [{"symbol": "Marinate", "ingredients": ["pork"],
                   "params": {"salt_pct": 1.0}}],
    }
    response = client.post("/api/evaluate", json=payload)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["final_states"]["pork"]["entity"]["mass_g"] == 200
    rows = data["report"]["nutrition"]["breakdown"]
    # 200 g × 1% salt × 60% retained × 393 mg Na/g salt.
    assert [r["sodium_mg"] for r in rows if r["source"] == "腌制·盐"] == [471.6]
    for invalid in (0, -1):
        bad = {**payload, "masses": {"pork": invalid}}
        assert client.post("/api/evaluate", json=bad).status_code == 422
