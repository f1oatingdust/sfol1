"""食材状态实测/文献库：水分锚定、营养数据与溯源校验（v0.2）。

数据来源类型严格区分 literature / estimated / measured，所有记录均带 reference；
导入真实批次检测数据后，可在内存中覆盖对应条目并驱动初始状态与营养估算。
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from sfol.state import DATA_DIR, clamp, load_ingredients


@dataclass(frozen=True)
class IngredientAssay:
    key: str
    name_zh: str
    source_type: str
    reference: str
    batch_id: str | None
    measured_at: str | None
    serving_g: float
    moisture_pct: float
    moisture_range: tuple[float, float]
    uncertainty_pct: float
    confidence: str
    protein_g: float
    fat_g: float
    carb_g: float
    sodium_mg: float
    lab_range: tuple[list[float], list[float]] | None = None

    @property
    def calories_per_100g(self) -> float:
        """由宏量营养素计算每 100g 能量（kcal，Atwater 系数 4/9/4）。"""
        return 4.0 * self.protein_g + 9.0 * self.fat_g + 4.0 * self.carb_g

    @property
    def moisture_fraction(self) -> float:
        return clamp(self.moisture_pct / 100.0)

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name_zh": self.name_zh,
            "source_type": self.source_type,
            "reference": self.reference,
            "batch_id": self.batch_id,
            "measured_at": self.measured_at,
            "serving_g": round(self.serving_g, 2),
            "moisture_pct": round(self.moisture_pct, 2),
            "moisture_range": [round(x, 2) for x in self.moisture_range],
            "uncertainty_pct": round(self.uncertainty_pct, 2),
            "confidence": self.confidence,
            "protein_g": round(self.protein_g, 2),
            "fat_g": round(self.fat_g, 2),
            "carb_g": round(self.carb_g, 2),
            "sodium_mg": round(self.sodium_mg, 2),
            "calories_per_100g": round(self.calories_per_100g, 2),
            "lab_range": [list(x) for x in self.lab_range] if self.lab_range else None,
        }


def _parse_assay(key: str, raw: dict[str, Any]) -> IngredientAssay:
    src = str(raw.get("source_type", "estimated")).lower()
    if src not in ("literature", "estimated", "measured"):
        raise ValueError(f"食材 {key} 的 source_type 非法：{src}")
    if not str(raw.get("reference", "")).strip():
        raise ValueError(f"食材 {key} 缺少 reference 溯源字段")
    rng = raw.get("moisture_range")
    if not isinstance(rng, (list, tuple)) or len(rng) != 2 or float(rng[0]) > float(rng[1]):
        raise ValueError(f"食材 {key} 的 moisture_range 非法")
    lab = raw.get("lab_range")
    lab_tuple = (list(lab[0]), list(lab[1])) if isinstance(lab, (list, tuple)) and len(lab) == 2 else None
    return IngredientAssay(
        key=key,
        name_zh=str(raw.get("name_zh", key)),
        source_type=src,
        reference=str(raw["reference"]),
        batch_id=raw.get("batch_id"),
        measured_at=raw.get("measured_at"),
        serving_g=float(raw.get("serving_g", 100.0)),
        moisture_pct=float(raw["moisture_pct"]),
        moisture_range=(float(rng[0]), float(rng[1])),
        uncertainty_pct=float(raw.get("uncertainty_pct", 2.0)),
        confidence=str(raw.get("confidence", "medium")),
        protein_g=float(raw.get("protein_g", 0.0)),
        fat_g=float(raw.get("fat_g", 0.0)),
        carb_g=float(raw.get("carb_g", 0.0)),
        sodium_mg=float(raw.get("sodium_mg", 0.0)),
        lab_range=lab_tuple,
    )


@lru_cache(maxsize=1)
def _base_assays() -> dict[str, IngredientAssay]:
    with (DATA_DIR / "ingredient_assays.json").open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return {key: _parse_assay(key, val) for key, val in raw["items"].items()}


_ASSAY_OVERRIDES: dict[str, IngredientAssay] = {}


def load_assays() -> dict[str, IngredientAssay]:
    """加载食材实测/文献库（唯一入口，含内存覆盖层）。"""
    merged = dict(_base_assays())
    merged.update(_ASSAY_OVERRIDES)
    return merged


def import_assays(items: dict[str, dict[str, Any]]) -> dict[str, IngredientAssay]:
    """导入真实批次检测结果（仅内存生效），返回导入后的完整库。"""
    if not isinstance(items, dict) or not items:
        raise ValueError("import_assays 需要非空的 items 字典")
    specs = load_ingredients()
    parsed: dict[str, IngredientAssay] = {}
    for key, raw in items.items():
        if key not in specs:
            raise ValueError(f"未知食材：{key}")
        if not isinstance(raw, dict):
            raise ValueError(f"食材 {key} 的记录必须是对象")
        merged = {**_assay_dict_or_empty(key), **raw}
        merged.setdefault("name_zh", specs[key].name_zh)
        parsed[key] = _parse_assay(key, merged)
    _ASSAY_OVERRIDES.update(parsed)
    return load_assays()


def _assay_dict_or_empty(key: str) -> dict[str, Any]:
    existing = load_assays().get(key)
    return existing.as_dict() if existing else {}


def clear_assay_overrides() -> None:
    """清除内存导入的覆盖层，恢复内置参考库。"""
    _ASSAY_OVERRIDES.clear()


def anchored_initial_state(key: str) -> Any:
    """用实测/文献水分锚定食材初始状态，其他状态字段沿用状态库。"""
    from sfol.state import FoodState

    specs = load_ingredients()
    if key not in specs:
        raise ValueError(f"未知食材：{key}")
    st = specs[key].instantiate()
    assay = load_assays().get(key)
    if assay is not None:
        st.water = assay.moisture_fraction
    return st


def validate_ingredients_against_assays() -> dict[str, Any]:
    """检查食材初始状态水分与实测/文献区间的一致性。"""
    specs = load_ingredients()
    assays = load_assays()
    items: dict[str, Any] = {}
    outside: list[str] = []
    deltas: list[float] = []
    for key, spec in specs.items():
        assay = assays.get(key)
        if assay is None:
            items[key] = {"status": "missing_assay"}
            outside.append(key)
            continue
        state_water = spec.initial.water * 100.0
        delta = state_water - assay.moisture_pct
        lo, hi = assay.moisture_range
        ok = lo <= state_water <= hi
        if not ok:
            outside.append(key)
        deltas.append(abs(delta))
        items[key] = {
            "state_water_pct": round(state_water, 2),
            "assay_water_pct": round(assay.moisture_pct, 2),
            "delta_pct": round(delta, 2),
            "range": [round(lo, 2), round(hi, 2)],
            "within_range": ok,
            "source_type": assay.source_type,
            "confidence": assay.confidence,
        }
    return {
        "ingredients": len(specs),
        "assays": len(assays),
        "coverage": round(len(assays) / max(1, len(specs)), 3),
        "within_range": len(specs) - len(outside),
        "outside_range": outside,
        "mean_abs_delta_pct": round(sum(deltas) / max(1, len(deltas)), 3),
        "max_abs_delta_pct": round(max(deltas) if deltas else 0.0, 3),
        "items": items,
    }


def assay_summary() -> dict[str, Any]:
    assays = load_assays()
    by_source: dict[str, int] = {}
    by_confidence: dict[str, int] = {}
    for a in assays.values():
        by_source[a.source_type] = by_source.get(a.source_type, 0) + 1
        by_confidence[a.confidence] = by_confidence.get(a.confidence, 0) + 1
    validation = validate_ingredients_against_assays()
    return {
        "version": "0.2.0",
        "count": len(assays),
        "by_source_type": by_source,
        "by_confidence": by_confidence,
        "overrides": len(_ASSAY_OVERRIDES),
        "validation": {k: v for k, v in validation.items() if k != "items"},
    }


def clone_assays() -> dict[str, IngredientAssay]:
    return copy.deepcopy(load_assays())
