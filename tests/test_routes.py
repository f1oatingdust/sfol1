import pytest
from sfol.generation import _thermal_key, _dish_name, generate_candidates


def test_route_equivalence():
    a = dict(symbol="PanFry", ingredients=["egg", "tomato"])
    b = dict(symbol="PanFry", ingredients=["tomato", "egg"], params={"temp_c": 175})
    assert _thermal_key([a]) == _thermal_key([b, dict(symbol="Finish", ingredients=[])])
    assert _thermal_key([a]) != _thermal_key([b, a])


def test_cut_label():
    for cut, label in [("Dice", "肉丁"), ("Slice", "肉片")]:
        assert label in _dish_name(["pork"], [dict(symbol=cut, ingredients=["pork"])])


def test_diverse_reproducible_routes_and_scores():
    args = dict(core_ingredients=["tofu", "pork", "duojiao"], template="duojiao", seed=17, count=3)
    rows = generate_candidates(**args)
    assert rows == generate_candidates(**args)
    assert len({_thermal_key(r["calls"]) for r in rows}) == 3
    for row in rows:
        s = row["score"]
        assert s["total"] == pytest.approx(s["sensory_base"] + s["novelty_bonus"], abs=.011)
        assert not s["violations"]


def test_nut_instruction():
    row = generate_candidates(["chicken_breast", "peanut"], "gongbao", seed=17, count=1)[0]
    assert "熟制的花生米" in row["explanation"]
