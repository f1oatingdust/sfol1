"""SFOL HTTP API 与静态工作台托管（v0.2）。"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from sfol import __version__
from sfol.assays import assay_summary, import_assays, load_assays, validate_ingredients_against_assays
from sfol.calibration import (
    active_profile_name,
    calibration_summary,
    fit_thermal_profile,
    get_profile,
    set_active_profile,
)
from sfol.constraints import check_constraints
from sfol.engine import execute_chain, normalize_calls
from sfol.generation import generate_candidates
from sfol.nutrition import NutritionProfile, profile_defaults
from sfol.operators.registry import operator_catalog
from sfol.projection import project_recipe
from sfol.scoring import evaluate_recipe, explain_report
from sfol.standards import standards_summary
from sfol.state import load_ingredients, load_recipes, load_templates

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(title="SFOL — 炒菜学算子库", version=__version__)


class EvaluateRequest(BaseModel):
    name: str = "未命名菜品"
    ingredients: list[str] = Field(min_length=1)
    calls: list[dict[str, Any]] = Field(default_factory=list)
    template: str = "duojiao"
    weights: list[float] | None = None
    novelty_lambda: float = 0.15
    check_feasibility: bool = True
    profile: dict[str, Any] | None = None
    use_assays: bool = False


class GenerateRequest(BaseModel):
    core_ingredients: list[str] = Field(min_length=1)
    template: str = "duojiao"
    mode: str = "auto"
    count: int = Field(default=5, ge=1, le=20)
    novelty_lambda: float = 0.15
    profile: dict[str, Any] | None = None
    use_assays: bool = False


class CalibrationSelectRequest(BaseModel):
    profile: str


class CalibrationFitRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    samples: list[dict[str, Any]] = Field(min_length=2)
    base: str | None = None
    source_type: str = "fitted_observation"
    reference: str = "由观测样本对数线性化拟合"
    activate: bool = False


class AssayImportRequest(BaseModel):
    items: dict[str, dict[str, Any]] = Field(min_length=1)


class ProjectRequest(BaseModel):
    name: str = "这道新菜"
    ingredients: list[str] = Field(min_length=1)
    calls: list[dict[str, Any]] = Field(default_factory=list)
    template: str = "duojiao"


def _to_error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": __version__,
        "operators": len(operator_catalog()),
        "assays": len(load_assays()),
        "standards": len(standards_summary()["items"]),
        "calibration": active_profile_name(),
    }


@app.get("/api/ingredients")
def ingredients() -> dict[str, Any]:
    specs = load_ingredients()
    return {
        key: {"id": key, "name_zh": spec.name_zh, "category": spec.category, "initial": spec.initial.as_dict(), "note": spec.note}
        for key, spec in specs.items()
    }


@app.get("/api/operators")
def operators() -> list[dict[str, Any]]:
    return operator_catalog()


@app.get("/api/templates")
def templates() -> dict[str, Any]:
    return {
        key: {
            "key": key,
            "name_zh": t.name_zh,
            "description": t.description,
            "target_taste": t.target_taste,
            "target_aroma": t.target_aroma,
            "target_color": t.target_color.as_list(),
            "target_gloss": t.target_gloss,
            "maillard_target": t.maillard_target,
            "weights": list(t.weights),
            "sauce_hint": t.sauce_hint,
            "finish_hint": t.finish_hint,
        }
        for key, t in load_templates().items()
    }


@app.get("/api/recipes")
def recipes() -> list[dict[str, Any]]:
    return [
        {"id": r.id, "name_zh": r.name_zh, "ingredients": list(r.ingredients), "template": r.template, "calls": [dict(c) for c in r.calls]}
        for r in load_recipes().values()
    ]


@app.get("/api/assays")
def assays() -> dict[str, Any]:
    """食材实测/文献库、水分一致性校验与溯源统计。"""
    return {
        "summary": assay_summary(),
        "items": {key: a.as_dict() for key, a in load_assays().items()},
        "validation": validate_ingredients_against_assays(),
    }


@app.post("/api/assays/import")
def assays_import(req: AssayImportRequest) -> dict[str, Any]:
    """导入真实批次检测数据（仅内存生效，不覆盖磁盘参考库）。"""
    try:
        import_assays(req.items)
    except (ValueError, KeyError) as exc:
        raise _to_error(exc) from exc
    return {"status": "ok", "summary": assay_summary()}


@app.get("/api/calibration")
def calibration() -> dict[str, Any]:
    """算子动力学标定 profile 与拟合入口说明。"""
    return calibration_summary()


@app.post("/api/calibration/select")
def calibration_select(req: CalibrationSelectRequest) -> dict[str, Any]:
    try:
        prof = set_active_profile(req.profile)
    except (ValueError, KeyError) as exc:
        raise _to_error(exc) from exc
    return {"status": "ok", "active": prof.name, "source_type": prof.source_type}


@app.post("/api/calibration/fit")
def calibration_fit(req: CalibrationFitRequest) -> dict[str, Any]:
    """用实验观测样本拟合速率常数并注册新 profile。"""
    try:
        prof, metrics = fit_thermal_profile(
            req.samples, req.name, base=req.base, source_type=req.source_type, reference=req.reference
        )
        if req.activate:
            set_active_profile(prof.name)
    except (ValueError, KeyError, TypeError) as exc:
        raise _to_error(exc) from exc
    return {"status": "ok", "profile": prof.as_dict(), "metrics": metrics, "active": active_profile_name()}


@app.get("/api/standards")
def standards() -> dict[str, Any]:
    """味型标准化比例库与感官目标区间。"""
    return standards_summary()


@app.get("/api/profile/defaults")
def profile_defaults_endpoint() -> dict[str, Any]:
    """个体化饮食预设、营养上限与用油折算说明。"""
    return profile_defaults()


@app.post("/api/project")
def project(req: ProjectRequest) -> dict[str, Any]:
    """把算子链投影为从头到尾的自然语言制作流程（备料、处理、火候、时长、贴士）。"""
    try:
        return project_recipe(req.name, req.ingredients, req.calls, req.template)
    except (ValueError, KeyError) as exc:
        raise _to_error(exc) from exc


@app.post("/api/evaluate")
def evaluate(req: EvaluateRequest) -> dict[str, Any]:
    try:
        prof = NutritionProfile.from_dict(req.profile) if req.profile is not None else None
        report, result = evaluate_recipe(
            req.name,
            req.ingredients,
            req.calls,
            req.template,
            weights=req.weights,
            novelty_lambda=req.novelty_lambda,
            check_feasibility=req.check_feasibility,
            profile=prof,
            use_assays=req.use_assays,
        )
    except (ValueError, KeyError) as exc:
        raise _to_error(exc) from exc
    return {
        "report": report.as_dict(),
        "explanation": explain_report(report),
        "traces": [t.as_dict() for t in result.traces],
        "final_states": result.final_state_dict(),
        "violations": report.violations,
        "calibration": active_profile_name(),
    }


@app.post("/api/generate")
def generate(req: GenerateRequest) -> dict[str, Any]:
    try:
        prof = NutritionProfile.from_dict(req.profile) if req.profile is not None else None
        candidates = generate_candidates(
            req.core_ingredients,
            req.template,
            mode=req.mode,
            count=req.count,
            novelty_lambda=req.novelty_lambda,
            profile=prof,
            use_assays=req.use_assays,
        )
    except (ValueError, KeyError) as exc:
        raise _to_error(exc) from exc
    return {
        "count": len(candidates),
        "template": req.template,
        "candidates": candidates,
        "profile": prof.as_dict() if prof is not None else None,
        "calibration": active_profile_name(),
        "use_assays": req.use_assays,
    }


@app.get("/api/demo")
def demo() -> dict[str, Any]:
    """文档 §5 最小示例：剁椒滑肉豆腐的初始候选与定向迭代修复对比。"""
    keys = ["tofu", "pork", "duojiao"]
    template = "duojiao"
    initial = [
        {"symbol": "Slice", "ingredients": ["tofu"], "params": {"thickness_mm": 10.0}},
        {"symbol": "PanFry", "ingredients": ["tofu"], "params": {"temp_c": 180.0, "duration_s": 120.0, "contact": "bottom"}},
        {"symbol": "Slice", "ingredients": ["pork"], "params": {"thickness_mm": 3.0}},
        {"symbol": "Marinate", "ingredients": ["pork"], "params": {"salt_pct": 1.0, "starch_pct": 2.0, "time_min": 5.0, "tenderizer": False}},
        {"symbol": "StirFry_slide", "ingredients": ["pork"], "params": {"temp_c": 150.0, "duration_s": 60.0, "toss_hz": 1.2}},
        {"symbol": "Aromatics", "ingredients": [], "params": {"kinds": ["garlic"], "temp_c": 165.0, "duration_s": 12.0}},
        {"symbol": "StirFry_high", "ingredients": ["tofu", "pork"], "params": {"temp_c": 190.0, "duration_s": 30.0, "toss_hz": 1.5}},
        {"symbol": "Sauce", "ingredients": [], "params": {"kind": "duojiao", "concentration": 1.0, "ratio": {"duojiao": 0.55, "soy": 0.10, "sugar": 0.12}}},
        {"symbol": "Thicken", "ingredients": [], "params": {"starch_pct": 1.0, "temp_c": 100.0}},
        {"symbol": "Finish", "ingredients": [], "params": {"kind": "scallion"}},
    ]
    # 检查时序违规（示例中 Aromatics 在 C 之后，演示剪枝检出）
    initial_violations = check_constraints(keys, initial, template)
    before_report, _ = evaluate_recipe("剁椒滑肉豆腐（初稿）", keys, initial, template, check_feasibility=True)
    repaired = copy.deepcopy(initial)
    for c in repaired:
        if c["symbol"] == "Marinate":
            c["params"]["salt_pct"] = 0.5
        if c["symbol"] == "Sauce":
            c["params"]["ratio"].pop("soy", None)
    # 按偏序重排：Aromatics 提前至 C 之前
    aromatics = [c for c in repaired if c["symbol"] == "Aromatics"]
    repaired = [c for c in repaired if c["symbol"] != "Aromatics"]
    first_c = next((i for i, c in enumerate(repaired) if c["symbol"] in ("PanFry", "StirFry_slide", "StirFry_high")), 0)
    repaired = repaired[:first_c] + aromatics + repaired[first_c:]
    after_report, after_result = evaluate_recipe("剁椒滑肉豆腐", keys, repaired, template, check_feasibility=True)
    return {
        "name": "剁椒滑肉豆腐",
        "ingredients": keys,
        "template": template,
        "initial": {
            "calls": initial,
            "violations": initial_violations,
            "report": before_report.as_dict(),
            "explanation": explain_report(before_report),
        },
        "repaired": {
            "calls": repaired,
            "violations": after_report.violations,
            "report": after_report.as_dict(),
            "explanation": explain_report(after_report),
            "traces": [t.as_dict() for t in after_result.traces],
            "final_states": after_result.final_state_dict(),
        },
    }


if WEB_DIR.exists():
    app.mount("/styles", StaticFiles(directory=str(WEB_DIR / "styles")), name="styles")
    app.mount("/scripts", StaticFiles(directory=str(WEB_DIR / "scripts")), name="scripts")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(str(WEB_DIR / "index.html"))
