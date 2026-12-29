from scripts.cut_demo import cases
from sfol.engine import execute_chain
from sfol.projection import project_recipe


def test_cut_matrix_and_replay():
    rows = list(cases())
    assert len({r["name"] for r in rows}) == len(rows) == 27
    for row in rows:
        result = execute_chain(row["ingredients"], row["calls"], strict=True, masses=row["masses"])
        assert result.entities[row["ingredients"][0]].mass_g == 200
        st = result.final_states[row["ingredients"][0]]
        assert st.thickness_mm == 6 and st.done >= .58
        if "切条" in row["name"]:
            assert "长条" in project_recipe(row["name"], row["ingredients"], row["calls"])["text"]
