"""One source lot per ingredient, with an immutable cut layout and shared mutable state.

The homogeneous pieces have nominal dimensions. Count is estimated by dividing
the input mass by the nominal cuboid volume at 1 g/cm³, then rounding. Each
piece receives an equal share of the actual input mass. Water and oil indices
are not mass balances, so we never infer a cooked weight from these indices.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite, prod
from typing import Any, Iterator

from sfol.assays import IngredientAssay
from sfol.state import FoodState

ASPECT = {"slice": (1, 6, 8), "strip": (1, 1, 8), "dice": (1, 1, 1)}
_AREA = {name: sum(1 / side for side in sides) for name, sides in ASPECT.items()}
DENSITY_G_PER_CM3 = 1.0


def cut_shape(symbol: str, params: dict[str, Any]) -> str | None:
    if symbol not in ("Slice", "Dice"):
        return None
    valid = ("slice", "strip") if symbol == "Slice" else ("dice",)
    shape = params.get("shape", valid[0])
    if shape not in valid:
        raise ValueError(f"{symbol} 未知几何形状：{shape}")
    return shape


@dataclass(frozen=True, slots=True)
class FoodEntity:
    source_key: str
    state: FoodState
    assay: IngredientAssay
    mass_g: float
    shape: str = "whole"
    cut_step: int = 0

    def __post_init__(self):
        if (isinstance(self.mass_g, bool) or not isinstance(self.mass_g, (int, float))
                or not 0 < self.mass_g <= 10000 or not isfinite(self.mass_g)):
            raise ValueError(f"{self.source_key} 克重应为 (0, 10000] 范围内的有限数值")
        if self.shape != "whole" and self.shape not in ASPECT:
            raise ValueError(f"未知几何形状：{self.shape}")

    def recut(self, shape: str, step: int) -> FoodEntity:
        return replace(self, shape=shape, cut_step=step)

    @property
    def area_factor(self) -> float:
        return _AREA.get(self.shape, 2.0)

    @property
    def dimensions_mm(self) -> tuple[float, ...] | None:
        if self.shape == "whole":
            return None
        return tuple(self.state.thickness_mm * n for n in ASPECT[self.shape])

    @property
    def piece_count(self) -> int:
        if self.shape == "whole":
            return 1
        nominal_mass = prod(ASPECT[self.shape]) * self.state.thickness_mm ** 3 * DENSITY_G_PER_CM3 / 1000
        return max(1, round(self.mass_g / nominal_mass))

    @property
    def piece_mass_g(self) -> float:
        return self.mass_g / self.piece_count

    def piece(self, index: int) -> PieceView:
        if not isinstance(index, int) or not 0 <= index < self.piece_count:
            raise IndexError(index)
        return PieceView(self, index)

    def iter_pieces(self) -> Iterator[PieceView]:
        for idx in range(self.piece_count):
            yield PieceView(self, idx)

    def as_dict(self) -> dict[str, Any]:
        count = self.piece_count
        dims = self.dimensions_mm
        return {
            "source_key": self.source_key, "cut_step": self.cut_step,
            "mass_g": self.mass_g, "shape": self.shape, "area_factor": self.area_factor,
            "dimensions_mm": list(dims) if dims else None,
            "piece_count": count, "piece_mass_g": self.mass_g / count,
            "density_assumption_g_cm3": DENSITY_G_PER_CM3 if dims else None,
            "fat_g": self.assay.fat_g, "protein_g": self.assay.protein_g,
            "carb_g": self.assay.carb_g, "sodium_mg": self.assay.sodium_mg,
            "assay_basis_g": 100, "assay_source": self.assay.source_type,
            "batch_id": self.assay.batch_id,
        }


@dataclass(frozen=True, slots=True)
class PieceView:
    """Lazy view into a homogeneous batch. No per-piece state allocation."""
    parent: FoodEntity
    index: int

    @property
    def source_key(self) -> str:
        return self.parent.source_key

    @property
    def mass_g(self) -> float:
        return self.parent.piece_mass_g

    @property
    def state(self) -> FoodState:
        return self.parent.state

    @property
    def assay(self) -> IngredientAssay:
        return self.parent.assay
