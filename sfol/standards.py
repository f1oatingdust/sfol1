"""味型比例标准库（v0.2）：标准配比查询、偏离检测与感官区间校验。"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from sfol.state import DATA_DIR, FlavorVector, load_templates


@dataclass(frozen=True)
class FlavorStandard:
    key: str
    name_zh: str
    standard_status: str
    source: str
    ingredients_g: dict[str, float]
    sauce_ratio: dict[str, float]
    sugar_acid_ratio: list[float]
    salt_pct_target: float
    sodium_mg_per_serving: float
    tolerance: float
    sensory_ranges: dict[str, list[float]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name_zh": self.name_zh,
            "standard_status": self.standard_status,
            "source": self.source,
            "ingredients_g": dict(self.ingredients_g),
            "sauce_ratio": dict(self.sauce_ratio),
            "sugar_acid_ratio": list(self.sugar_acid_ratio),
            "salt_pct_target": self.salt_pct_target,
            "sodium_mg_per_serving": self.sodium_mg_per_serving,
            "tolerance": self.tolerance,
            "sensory_ranges": copy.deepcopy(self.sensory_ranges),
        }


@lru_cache(maxsize=1)
def _raw_standards() -> dict[str, Any]:
    with (DATA_DIR / "flavor_standards.json").open("r", encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def load_standards() -> dict[str, FlavorStandard]:
    raw = _raw_standards()
    return {
        key: FlavorStandard(
            key=key,
            name_zh=val["name_zh"],
            standard_status=val["standard_status"],
            source=val["source"],
            ingredients_g={k: float(v) for k, v in val["ingredients_g"].items()},
            sauce_ratio={k: float(v) for k, v in val["sauce_ratio"].items()},
            sugar_acid_ratio=[float(x) for x in val["sugar_acid_ratio"]],
            salt_pct_target=float(val["salt_pct_target"]),
            sodium_mg_per_serving=float(val["sodium_mg_per_serving"]),
            tolerance=float(val["tolerance"]),
            sensory_ranges={k: [float(x) for x in v] for k, v in val["sensory_ranges"].items()},
        )
        for key, val in raw["standards"].items()
    }


def get_standard(template_key: str) -> FlavorStandard:
    standards = load_standards()
    if template_key not in standards:
        raise ValueError(f"未知味型标准：{template_key}")
    return standards[template_key]


def standard_sauce_ratio(template_key: str) -> dict[str, float]:
    """返回可直接注入 Sauce.ratio 的标准化配比。"""
    return dict(get_standard(template_key).sauce_ratio)


def check_ratio_deviation(template_key: str, ratio: dict[str, float] | None) -> dict[str, Any]:
    """检查给定 Sauce.ratio 与标准配比的偏离度（0 = 完全一致）。"""
    std = get_standard(template_key)
    given = {k: float(v) for k, v in (ratio or {}).items()}
    keys = sorted(set(std.sauce_ratio) | set(given))
    deviations: dict[str, float] = {}
    suggestions: list[str] = []
    for key in keys:
        target = std.sauce_ratio.get(key, 0.0)
        actual = given.get(key, 0.0)
        dev = abs(actual - target) / max(target, 0.05)
        deviations[key] = round(dev, 3)
        if dev > std.tolerance:
            direction = "偏高" if actual > target else "偏低/缺失"
            suggestions.append(f"{key} {direction}（标准 {target:.2f}，当前 {actual:.2f}）")
    vals = list(deviations.values()) or [0.0]
    max_dev = max(vals)
    rms = math.sqrt(sum(v * v for v in vals) / len(vals))
    return {
        "template": template_key,
        "tolerance": std.tolerance,
        "within_tolerance": max_dev <= std.tolerance,
        "max_deviation": round(max_dev, 3),
        "rms_deviation": round(rms, 3),
        "deviations": deviations,
        "suggestions": suggestions,
    }


def check_sensory_deviation(template_key: str, flavor: FlavorVector) -> dict[str, Any]:
    """检查成品风味强度是否落在味型标准的感官目标区间内。"""
    std = get_standard(template_key)
    out: dict[str, Any] = {}
    for dim, (lo, hi) in std.sensory_ranges.items():
        val = flavor.get(dim)
        if val < lo or val > hi:
            out[dim] = {"actual": round(val, 3), "range": [lo, hi], "direction": "偏高" if val > hi else "偏低"}
    return {"within_ranges": not out, "out_of_range": out}


def standards_summary() -> dict[str, Any]:
    standards = load_standards()
    templates = load_templates()
    return {
        "version": "0.2.0",
        "base_serving_g": _raw_standards()["base_serving_g"],
        "count": len(standards),
        "covers_all_templates": set(standards) == set(templates),
        "items": {key: s.as_dict() for key, s in standards.items()},
    }
