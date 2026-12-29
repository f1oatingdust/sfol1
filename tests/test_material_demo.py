from scripts.material_demo import cases
from sfol.engine import execute_chain


def test_material_matrix_and_replay():
    rows = list(cases())
    assert len(rows) == 12
    assert {row["ingredients"][0] for row in rows} == {
        "pork", "beef", "chicken_breast", "tofu", "potato", "carrot"
    }
    for a, b in zip(rows[::2], rows[1::2]):
        assert a["ingredients"] == b["ingredients"]
        key, = a["ingredients"]
        assert a["calls"][0] == b["calls"][0]
        assert a["calls"][0]["params"] == {"shape": "slice", "thickness_mm": 6}
        assert [row["calls"][1]["symbol"] for row in (a, b)] == ["PanFry", "StirFry_high"]
        results = []
        for row in (a, b):
            hot = row["calls"][1]["params"]
            assert hot["temp_c"] == 180
            assert hot["duration_s"] > 0
            result = execute_chain([key], row["calls"], strict=True, masses=row["masses"])
            assert result.entities[key].mass_g == 200
            assert result.final_states[key].done >= (.82 if key in {"pork", "beef", "chicken_breast"} else .58)
            results.append(result)
        assert results[0].traces[0].after == results[1].traces[0].after
        assert results[0].final_states[key].flavor.get("maillard") != results[1].final_states[key].flavor.get("maillard")
