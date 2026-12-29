"""SFOL 状态空间：食材状态向量、风味向量、LAB 色彩与基础数据加载。

所有数值为 v0.1 近似标定值，见 data/*.json 的 note 字段；核心引擎不依赖外部服务。
"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

DATA_DIR = Path(__file__).resolve().parent / "data"

TASTE_DIMS = ("salty", "umami", "sweet", "sour", "bitter", "spicy", "numbing")
AROMA_DIMS = ("aromatic", "maillard", "fermented", "volatile")
OFF_DIMS = ("burnt", "fishy", "rancid")
ALL_FLAVOR_DIMS = TASTE_DIMS + AROMA_DIMS + OFF_DIMS


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    """将标量限制在给定闭区间内。"""
    return max(lo, min(hi, value))


def cosine_similarity(a: Iterable[float], b: Iterable[float]) -> float:
    """两向量的余弦相似度；零向量与任何向量相似度为 0。"""
    va, vb = list(a), list(b)
    dot = sum(x * y for x, y in zip(va, vb))
    na = math.sqrt(sum(x * x for x in va))
    nb = math.sqrt(sum(y * y for y in vb))
    if na <= 1e-9 or nb <= 1e-9:
        return 0.0
    return clamp(dot / (na * nb), -1.0, 1.0)


def delta_e76(c1: "LAB", c2: "LAB") -> float:
    """CIE76 色差（LAB 欧氏距离）。"""
    return math.sqrt((c1.L - c2.L) ** 2 + (c1.a - c2.a) ** 2 + (c1.b - c2.b) ** 2)


@dataclass
class FlavorVector:
    """呈味 / 呈香 / 异味三维强度向量，各维度 ∈ [0,1]。"""

    values: dict[str, float] = field(default_factory=lambda: {k: 0.0 for k in ALL_FLAVOR_DIMS})

    def __post_init__(self) -> None:
        for dim in ALL_FLAVOR_DIMS:
            self.values[dim] = clamp(float(self.values.get(dim, 0.0)))
        for key in list(self.values):
            if key not in ALL_FLAVOR_DIMS:
                del self.values[key]

    @classmethod
    def from_dict(cls, data: dict[str, float] | None) -> "FlavorVector":
        return cls({k: float(data.get(k, 0.0)) if data else 0.0 for k in ALL_FLAVOR_DIMS})

    def clone(self) -> "FlavorVector":
        return FlavorVector(dict(self.values))

    def get(self, dim: str) -> float:
        return self.values.get(dim, 0.0)

    def add(self, **deltas: float) -> None:
        for dim, delta in deltas.items():
            if dim in self.values:
                self.values[dim] = clamp(self.values[dim] + delta)

    def set_max(self, **targets: float) -> None:
        """风味叠加取较强者，避免同种香气无限线性累加。"""
        for dim, target in targets.items():
            if dim in self.values:
                self.values[dim] = clamp(max(self.values[dim], target))

    def scale(self, factor: float) -> None:
        for dim in self.values:
            self.values[dim] = clamp(self.values[dim] * factor)

    def taste(self) -> list[float]:
        return [self.values[d] for d in TASTE_DIMS]

    def aroma(self) -> list[float]:
        return [self.values[d] for d in AROMA_DIMS]

    def off_sum(self) -> float:
        return sum(self.values[d] for d in OFF_DIMS) / len(OFF_DIMS)

    def as_dict(self) -> dict[str, float]:
        return {d: round(self.values[d], 4) for d in ALL_FLAVOR_DIMS}


@dataclass
class Texture:
    """二维质构向量：硬度 × 弹性。"""

    hardness: float = 0.3
    springiness: float = 0.5

    @property
    def label(self) -> str:
        if self.hardness >= 0.62 and self.springiness <= 0.30:
            return "酥"
        if self.hardness >= 0.55:
            return "韧"
        if self.springiness >= 0.58 and self.hardness <= 0.45:
            return "脆"
        return "软"

    def clone(self) -> "Texture":
        return Texture(self.hardness, self.springiness)

    def as_dict(self) -> dict[str, Any]:
        return {"hardness": round(self.hardness, 4), "springiness": round(self.springiness, 4), "label": self.label}


@dataclass
class LAB:
    """CIE LAB 色彩空间三元组。"""

    L: float = 50.0
    a: float = 0.0
    b: float = 0.0

    def clone(self) -> "LAB":
        return LAB(self.L, self.a, self.b)

    def as_list(self) -> list[float]:
        return [round(self.L, 3), round(self.a, 3), round(self.b, 3)]


@dataclass
class FoodState:
    """食材在任意时刻的完整状态向量。"""

    done: float = 0.0
    water: float = 0.75
    surface_temp: float = 20.0
    texture: Texture = field(default_factory=Texture)
    color: LAB = field(default_factory=LAB)
    flavor: FlavorVector = field(default_factory=FlavorVector)
    thickness_mm: float = 8.0
    surface_oil: float = 0.0
    gloss: float = 0.15
    color_uniformity: float = 0.95

    def clone(self) -> "FoodState":
        return FoodState(
            done=self.done,
            water=self.water,
            surface_temp=self.surface_temp,
            texture=self.texture.clone(),
            color=self.color.clone(),
            flavor=self.flavor.clone(),
            thickness_mm=self.thickness_mm,
            surface_oil=self.surface_oil,
            gloss=self.gloss,
            color_uniformity=self.color_uniformity,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FoodState":
        tex = data.get("texture", {})
        col = data.get("color", [])
        return cls(
            done=clamp(float(data.get("done", 0.0))),
            water=clamp(float(data.get("water", 0.75))),
            surface_temp=float(data.get("surface_temp", 20.0)),
            texture=Texture(clamp(float(tex[0] if isinstance(tex, (list, tuple)) else tex.get("hardness", 0.3))),
                            clamp(float(tex[1] if isinstance(tex, (list, tuple)) else tex.get("springiness", 0.5)))),
            color=LAB(float(col[0]), float(col[1]), float(col[2])) if len(col) >= 3 else LAB(),
            flavor=FlavorVector.from_dict(data.get("flavor")),
            thickness_mm=max(0.5, float(data.get("thickness_mm", 8.0))),
            surface_oil=clamp(float(data.get("surface_oil", 0.0))),
            gloss=clamp(float(data.get("gloss", 0.15))),
            color_uniformity=clamp(float(data.get("color_uniformity", 0.95))),
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "done": round(self.done, 4),
            "water": round(self.water, 4),
            "surface_temp": round(self.surface_temp, 2),
            "texture": self.texture.as_dict(),
            "color": self.color.as_list(),
            "flavor": self.flavor.as_dict(),
            "thickness_mm": round(self.thickness_mm, 2),
            "surface_oil": round(self.surface_oil, 4),
            "gloss": round(self.gloss, 4),
            "color_uniformity": round(self.color_uniformity, 4),
        }


@dataclass(frozen=True)
class IngredientSpec:
    name_zh: str
    category: str
    initial: FoodState
    note: str = ""

    def instantiate(self) -> FoodState:
        return self.initial.clone()


@dataclass(frozen=True)
class FlavorTemplate:
    key: str
    name_zh: str
    description: str
    target_taste: dict[str, float]
    target_aroma: dict[str, float]
    target_color: LAB
    target_gloss: float
    maillard_target: float
    weights: tuple[float, float, float]
    sauce_hint: dict[str, Any]
    finish_hint: str

    def taste_vector(self) -> list[float]:
        return [self.target_taste.get(d, 0.0) for d in TASTE_DIMS]

    def aroma_vector(self) -> list[float]:
        return [self.target_aroma.get(d, 0.0) for d in AROMA_DIMS]


@dataclass(frozen=True)
class Recipe:
    id: str
    name_zh: str
    ingredients: tuple[str, ...]
    template: str
    calls: tuple[dict[str, Any], ...]


def _read_json(filename: str) -> dict[str, Any]:
    with (DATA_DIR / filename).open("r", encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def load_ingredients() -> dict[str, IngredientSpec]:
    """加载食材初始状态库（唯一入口）。"""
    raw = _read_json("ingredients.json")["ingredients"]
    return {
        key: IngredientSpec(
            name_zh=val["name_zh"],
            category=val["category"],
            initial=FoodState.from_dict(val["initial"]),
            note=val.get("note", ""),
        )
        for key, val in raw.items()
    }


@lru_cache(maxsize=1)
def load_templates() -> dict[str, FlavorTemplate]:
    """加载味型模板库（唯一入口）。"""
    raw = _read_json("flavor_templates.json")["templates"]
    return {
        key: FlavorTemplate(
            key=key,
            name_zh=val["name_zh"],
            description=val["description"],
            target_taste=val["target_taste"],
            target_aroma=val["target_aroma"],
            target_color=LAB(*val["target_color"]),
            target_gloss=float(val["target_gloss"]),
            maillard_target=float(val["maillard_target"]),
            weights=tuple(float(w) for w in val["weights"]),
            sauce_hint=val.get("sauce_hint", {}),
            finish_hint=val.get("finish_hint", ""),
        )
        for key, val in raw.items()
    }


@lru_cache(maxsize=1)
def load_recipes() -> dict[str, Recipe]:
    """加载种子菜谱库（唯一入口，供 generation 使用）。"""
    raw = _read_json("recipes.json")["recipes"]
    return {
        item["id"]: Recipe(
            id=item["id"],
            name_zh=item["name_zh"],
            ingredients=tuple(item["ingredients"]),
            template=item["template"],
            calls=tuple(copy.deepcopy(c) for c in item["calls"]),
        )
        for item in raw
    }
