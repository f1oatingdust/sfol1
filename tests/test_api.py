"""HTTP API 契约与响应体内容核验。"""

from fastapi.testclient import TestClient

from sfol.api import app

client = TestClient(app)


def test_health_and_catalogs():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["operators"] == 20
    ing = client.get("/api/ingredients").json()
    assert "tofu" in ing and ing["tofu"]["name_zh"] == "嫩豆腐"
    ops = client.get("/api/operators").json()
    assert len(ops) == 20 and {o["phase"] for o in ops} == {"P", "C", "S", "M"}
    assert "duojiao" in client.get("/api/templates").json()
    assert client.get("/api/recipes").status_code == 404  # 不提供预置硬编码菜谱库


def test_evaluate_endpoint_body():
    payload = {
        "name": "测试链",
        "ingredients": ["tofu"],
        "calls": [
            {"symbol": "Aromatics", "ingredients": [], "params": {"kinds": ["garlic"], "temp_c": 165.0}},
            {"symbol": "PanFry", "ingredients": ["tofu"], "params": {"temp_c": 180.0, "duration_s": 120.0}},
            {"symbol": "Sauce", "ingredients": [], "params": {"kind": "duojiao", "ratio": {"duojiao": 0.5}}},
            {"symbol": "Finish", "ingredients": [], "params": {"kind": "scallion"}},
        ],
        "template": "duojiao",
    }
    r = client.post("/api/evaluate", json=payload)
    assert r.status_code == 200
    body = r.json()
    assert body["report"]["name"] == "测试链"
    assert body["report"]["violations"] == []
    assert len(body["traces"]) == 4
    assert body["traces"][1]["delta"]["tofu"]["done"] > 0
    assert "tofu" in body["final_states"]


def test_generate_endpoint_body():
    r = client.post("/api/generate", json={"core_ingredients": ["tofu", "pork", "duojiao"], "template": "duojiao", "mode": "compose", "count": 3})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] >= 1
    assert all(c["name"] and c["calls"] for c in body["candidates"])
    assert all(c["score"]["violations"] == [] for c in body["candidates"])


def test_demo_endpoint_compare():
    r = client.get("/api/demo")
    assert r.status_code == 200
    body = r.json()
    assert body["name"] and body["repaired"]["calls"]
    assert len(body["initial"]["violations"]) >= 1
    assert body["repaired"]["violations"] == []
    assert body["repaired"]["report"]["total"] > body["initial"]["report"]["total"]


def test_error_codes():
    assert client.post("/api/generate", json={"core_ingredients": [], "template": "duojiao"}).status_code == 422
    r = client.post("/api/evaluate", json={"ingredients": ["tofu"], "calls": [], "template": "not_exist"})
    assert r.status_code == 400 and "未知味型" in r.json()["detail"]
    r = client.post("/api/evaluate", json={"ingredients": ["unicorn"], "calls": [], "template": "duojiao"})
    assert r.status_code == 400 and "未知食材" in r.json()["detail"]


def test_index_and_static_assets():
    r = client.get("/")
    assert r.status_code == 200 and "把炒菜" in r.text and "SFOL" in r.text
    for path in ("/styles/tokens.css", "/styles/base.css", "/styles/components.css", "/scripts/main.js"):
        asset = client.get(path)
        assert asset.status_code == 200 and len(asset.text) > 100
