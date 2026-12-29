"""状态空间与数据加载测试。"""

from sfol.state import (
    FoodState,
    FlavorVector,
    LAB,
    Texture,
    clamp,
    cosine_similarity,
    delta_e76,
    load_ingredients,
    load_recipes,
    load_templates,
)


def test_data_integrity():
    ing, tpl, rec = load_ingredients(), load_templates(), load_recipes()
    assert len(ing) >= 18
    assert len(tpl) >= 7
    assert len(rec) >= 10
    for key, spec in ing.items():
        st = spec.initial
        assert 0 <= st.done <= 1 and 0 <= st.water <= 1
        assert all(0 <= st.flavor.get(d) <= 1 for d in st.flavor.values)
    for r in rec.values():
        assert all(k in ing for k in r.ingredients)
        assert r.template in tpl
        assert all("symbol" in c and "params" in c for c in r.calls)


def test_clone_is_independent():
    st = FoodState.from_dict(load_ingredients()["tofu"].initial.as_dict())
    copy = st.clone()
    copy.flavor.add(salty=0.5)
    copy.color.L = 10.0
    copy.texture.hardness = 0.99
    assert st.flavor.get("salty") == 0.0
    assert st.color.L == 88.0
    assert st.texture.hardness == 0.16


def test_flavor_vector_clamps_and_filters():
    fv = FlavorVector.from_dict({"salty": 2.5, "unknown_dim": 1.0})
    assert fv.get("salty") == 1.0
    assert "unknown_dim" not in fv.as_dict()
    fv.add(salty=-3.0)
    assert fv.get("salty") == 0.0


def test_color_and_similarity_math():
    assert delta_e76(LAB(50, 0, 0), LAB(50, 0, 0)) == 0.0
    assert abs(delta_e76(LAB(50, 0, 0), LAB(60, 0, 0)) - 10.0) < 1e-9
    assert abs(cosine_similarity([1, 0], [1, 0]) - 1.0) < 1e-9
    assert cosine_similarity([0, 0], [1, 1]) == 0.0
    assert clamp(5.0) == 1.0 and clamp(-1.0) == 0.0


def test_texture_label():
    assert Texture(0.36, 0.62).label == "脆"
    assert Texture(0.72, 0.14).label == "酥"
    assert Texture(0.60, 0.30).label == "韧"
