"""自然语言流程投影模块与 API 测试。"""

import pytest
from fastapi.testclient import TestClient

from sfol.api import app, demo
from sfol.projection import project_recipe
from sfol.operators.registry import operator_catalog
from sfol.generation import generate_candidates

client = TestClient(app)

ORDER = {"prep": 0, "aroma": 1, "cook": 2, "sauce": 3, "finish": 4}


def _sample_call(op):
    params = dict(op["default_params"])
    if "kinds" in op["required_params"]:
        params["kinds"] = ["garlic", "scallion"]
    if op["symbol"] == "Sauce":
        params["kind"] = "duojiao"
        params["ratio"] = {"duojiao": 0.5, "sugar": 0.2}
    if op["symbol"] == "DoubleFry":
        params.update({"t1_c": 165.0, "t1_s": 90.0, "t2_c": 195.0, "t2_s": 35.0})
    target = ["pork"] if op["applicable"] == "protein" else ["tofu"]
    ingredients = target if op["phase"] in ("P", "C") else []
    return {"symbol": op["symbol"], "ingredients": ingredients, "params": params}


def test_all_20_operators_project_readable_text():
    ops = operator_catalog()
    assert len(ops) == 20
    for op in ops:
        call = _sample_call(op)
        wf = project_recipe("投影测试", ["tofu", "pork"], [call], "duojiao")
        assert len(wf["steps"]) == 1
        step = wf["steps"][0]
        assert len(step["text"]) > 15 and "None" not in step["text"]
        assert len(step["hint"]) >= 6
        assert step["symbol"] == op["symbol"]
        assert step["text"] in wf["text"]


def test_projection_preserves_parameters_and_durations():
    calls = [
        {"symbol": "Slice", "ingredients": ["tofu"], "params": {"thickness_mm": 10.0}},
        {"symbol": "Marinate", "ingredients": ["pork"], "params": {"salt_pct": 0.5, "starch_pct": 2.0, "time_min": 5.0}},
        {"symbol": "Aromatics", "ingredients": [], "params": {"kinds": ["garlic"], "temp_c": 165.0, "duration_s": 12.0}},
        {"symbol": "PanFry", "ingredients": ["tofu"], "params": {"temp_c": 180.0, "duration_s": 120.0}},
        {"symbol": "DoubleFry", "ingredients": ["pork"], "params": {"t1_c": 165.0, "t1_s": 90.0, "t2_c": 195.0, "t2_s": 35.0}},
        {"symbol": "Finish", "ingredients": [], "params": {"kind": "scallion"}},
    ]
    wf = project_recipe("参数核对", ["tofu", "pork"], calls, "duojiao")
    joined = " ".join(s["text"] for s in wf["steps"])
    assert "10 毫米" in joined and "1 厘米" in joined
    assert "0.5%" in joined and "5 分钟" in joined
    assert "165°C" in joined and "12 秒" in joined
    assert "180°C" in joined and "2 分钟" in joined
    assert "165°C" in joined and "195°C" in joined and "90 秒" in joined and "35 秒" in joined
    assert "葱花" in joined
    assert wf["estimated_times"]["marinate_seconds"] == 300
    assert wf["estimated_times"]["cook_seconds"] == 12 + 120 + 125


def test_projection_reorders_into_kitchen_workflow():
    # 原链时序混乱（Finish 在前、Slice 在后），投影应按厨房实际流程重排
    raw = demo()["initial"]["calls"]
    wf = project_recipe("乱序测试", ["tofu", "pork", "duojiao"], raw, "duojiao")
    keys = [ORDER[s["stage_key"]] for s in wf["steps"]]
    assert keys == sorted(keys)
    assert wf["steps"][0]["stage_key"] == "prep"


def test_primitive_generated_all_projectable():
    for r in generate_candidates(["broccoli", "chicken_breast"], "qingchao", count=3, seed=9) + generate_candidates(["lotus_root", "pork"], "tangcu", count=2, seed=5):
        wf = project_recipe(r["name"], r["ingredients"], r["calls"], r["template"])
        assert len(wf["steps"]) == len(r["calls"])
        assert wf["ingredients_list"] and wf["estimated_times"]["total_seconds"] > 0


def test_projection_errors():
    with pytest.raises(ValueError, match="未知食材"):
        project_recipe("坏食材", ["unicorn"], [], "duojiao")
    with pytest.raises(ValueError, match="未知味型模板"):
        project_recipe("坏模板", ["tofu"], [], "not_tpl")
    with pytest.raises(ValueError):
        project_recipe("坏算子", ["tofu"], [{"symbol": "Teleport", "params": {}}], "duojiao")


def test_project_endpoint_contract():
    d = demo()
    r = client.post("/api/project", json={
        "name": d["name"], "ingredients": d["ingredients"],
        "calls": d["repaired"]["calls"], "template": d["template"],
    })
    assert r.status_code == 200
    body = r.json()
    for key in ("overview", "ingredients_list", "estimated_times", "steps", "tips", "text"):
        assert key in body
    assert len(body["steps"]) == len(d["repaired"]["calls"])
    assert "食材准备" in body["text"] and "小贴士" in body["text"]
    bad = client.post("/api/project", json={"ingredients": ["unicorn"], "calls": [], "template": "duojiao"})
    assert bad.status_code == 400 and "未知食材" in bad.json()["detail"]
    empty = client.post("/api/project", json={"ingredients": [], "calls": [], "template": "duojiao"})
    assert empty.status_code == 422
