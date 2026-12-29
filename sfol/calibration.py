"""算子参数标定库（v0.2）：可插拔动力学 profile 与观测驱动的最小二乘拟合。

默认 profile 与 v0.1 数值完全一致，保证向后兼容；传入真实实验观测样本后可
拟合 maillard 的 k0/Q10、水分蒸发 k0、焦糊 k0/Q10 与各热加工模式的熟化速率，
并注册为新的活动 profile。所有来源类型显式标注，不伪装成实测。
"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Iterable

from sfol.state import DATA_DIR, clamp

VALID_MODES = ("high", "slide", "dry", "pan", "fry1", "fry2")


@dataclass(frozen=True)
class CalibrationProfile:
    name: str
    data: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        out = copy.deepcopy(self.data)
        out["name"] = self.name
        return out

    @property
    def name_zh(self) -> str:
        return str(self.data.get("name_zh", self.name))

    @property
    def source_type(self) -> str:
        return str(self.data.get("source_type", "unknown"))

    @property
    def dt_s(self) -> float:
        return float(self.data.get("dt_s", 0.25))

    @property
    def modes(self) -> dict[str, dict[str, float]]:
        return self.data["modes"]


@lru_cache(maxsize=1)
def _base_profiles() -> dict[str, dict[str, Any]]:
    with (DATA_DIR / "calibration.json").open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return raw["profiles"]


_PROFILES: dict[str, CalibrationProfile] = {
    name: CalibrationProfile(name, copy.deepcopy(data)) for name, data in _base_profiles().items()
}
_DEFAULT_NAME: str = "v0.1_baseline"
_ACTIVE_NAME: str = _DEFAULT_NAME


def list_profiles() -> list[str]:
    return sorted(_PROFILES.keys())


def get_profile(name: str) -> CalibrationProfile:
    if name not in _PROFILES:
        raise ValueError(f"未知标定 profile：{name}")
    return _PROFILES[name]


def active_profile() -> CalibrationProfile:
    return _PROFILES[_ACTIVE_NAME]


def active_profile_name() -> str:
    return _ACTIVE_NAME


def set_active_profile(name: str) -> CalibrationProfile:
    prof = get_profile(name)
    global _ACTIVE_NAME
    _ACTIVE_NAME = prof.name
    return prof


def register_profile(profile: CalibrationProfile) -> None:
    """注册拟合得到的新 profile（内存态，重启后回到内置 profile）。"""
    _PROFILES[profile.name] = profile


def reset_profiles() -> None:
    """恢复内置 profile 与默认活动 profile。"""
    global _ACTIVE_NAME
    _PROFILES.clear()
    for name, data in _base_profiles().items():
        _PROFILES[name] = CalibrationProfile(name, copy.deepcopy(data))
    _ACTIVE_NAME = _DEFAULT_NAME


def calibration_summary() -> dict[str, Any]:
    return {
        "version": "0.2.0",
        "default": _DEFAULT_NAME,
        "active": _ACTIVE_NAME,
        "profiles": {name: prof.as_dict() for name, prof in _PROFILES.items()},
        "fitting": {
            "endpoint": "POST /api/calibration/fit",
            "method": "对数线性化普通最小二乘（Arrhenius Q10 模型）",
            "observed_fields": ["observed_maillard", "observed_water_loss", "observed_burnt", "observed_done"],
            "note": "拟合结果仅保存在当前进程内存，可导出 as_dict 后写入 calibration.json 持久化",
        },
    }


def _ols(xs: list[float], ys: list[float]) -> tuple[float, float, float, float]:
    """一元普通最小二乘：返回 (slope, intercept, R², RMSE)。"""
    n = len(xs)
    if n < 2:
        raise ValueError("拟合至少需要 2 个观测点")
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = 0.0 if sxx < 1e-12 else sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    intercept = my - slope * mx
    yhat = [intercept + slope * x for x in xs]
    ss_res = sum((y - yh) ** 2 for y, yh in zip(ys, yhat))
    ss_tot = sum((y - my) ** 2 for y in ys)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 1e-12 else 1.0
    return slope, intercept, r2, math.sqrt(ss_res / n)


def _sample_basis(sample: dict[str, Any], data: dict[str, Any]) -> dict[str, float]:
    """按完整时间步积分线性化基底，供反解速率常数（与 integrate_thermal 同步演化 done/water）。"""
    mode = str(sample.get("mode", "high"))
    if mode not in VALID_MODES:
        raise ValueError(f"样本 mode 非法：{mode}")
    f = data["modes"][mode]
    th = data["thermal"]
    dm = data["done"]
    ma = data["maillard"]
    wt = data["water"]
    bu = data["burnt"]

    temp_c = float(sample["temp_c"])
    duration_s = float(sample["duration_s"])
    thickness = max(1.0, float(sample.get("thickness_mm", 8.0)))
    water = clamp(float(sample.get("water", 0.75)))
    surface_oil = clamp(float(sample.get("surface_oil", 0.0)))
    done = clamp(float(sample.get("initial_done", 0.0)))
    contact = str(sample.get("contact", "bottom"))

    thickness_factor = clamp(
        (thickness / float(th["thickness_ref_mm"])) ** float(th["thickness_exponent"]),
        float(th["thickness_factor_lo"]),
        float(th["thickness_factor_hi"]),
    )
    steps = max(1, int(math.ceil(duration_s / float(data["dt_s"]))))
    dt = duration_s / steps
    contact_penalty = float(th["contact_pan_penalty"]) if (mode == "pan" and contact == "bottom") else 1.0

    maillard_base = water_base = burnt_base = done_base = 0.0
    surf_temp = surf_temp_sum = 0.0
    base_ratio = float(wt["base_ratio"])
    for _ in range(steps):
        p = dt / thickness_factor
        surf_temp = temp_c - float(th["cooling_coeff"]) * water * (1.0 - float(th["oil_cooling_relief"]) * surface_oil)
        surf_temp_sum += surf_temp
        oil_shield = 1.0 - float(th["oil_shield_coeff"]) * surface_oil
        maillard_base += float(f["maillard"]) * oil_shield * p * (1.0 - 0.45 * done)
        water_base += max(0.0, (temp_c - float(wt["ref_c"])) / float(wt["span_c"])) * float(f["water"]) * oil_shield * p * (base_ratio + (1.0 - base_ratio) * water)
        burnt_base += float(f["burnt"]) * contact_penalty * p * (1.0 + 2.0 * max(0.0, done - 0.85))
        done_base += (2.0 ** ((temp_c - float(f["done_ref"])) / float(dm["ref_c_span"]))) * p * (1.0 - float(dm["water_relief"]) * water) * (1.0 - float(dm["saturation"]) * done)
        # 用基线速率同步演化样本状态，使基底与积分轨迹一致
        k_done_est = float(f["done_k"]) * (2.0 ** ((temp_c - float(f["done_ref"])) / float(dm["ref_c_span"]))) * (1.0 - float(dm["water_relief"]) * water)
        k_water_est = float(wt["k0"]) * max(0.0, (temp_c - float(wt["ref_c"])) / float(wt["span_c"])) * float(f["water"]) * oil_shield
        done = clamp(done + k_done_est * p * (1.0 - float(dm["saturation"]) * done))
        water = clamp(water - k_water_est * p * (base_ratio + (1.0 - base_ratio) * water))

    return {
        "mode": mode,
        "temp_c": temp_c,
        "surf_temp": surf_temp_sum / steps,
        "maillard_x": (surf_temp_sum / steps - float(ma["ref_c"])) / 10.0,
        "burnt_x": (surf_temp_sum / steps - float(bu["ref_c"])) / 10.0,
        "maillard_base": maillard_base,
        "water_base": water_base,
        "burnt_base": burnt_base,
        "done_base": done_base,
    }


def fit_thermal_profile(
    samples: Iterable[dict[str, Any]],
    name: str,
    base: str | None = None,
    source_type: str = "fitted_observation",
    reference: str = "由观测样本对数线性化拟合（调用方需提供溯源说明）",
) -> tuple[CalibrationProfile, dict[str, Any]]:
    """基于实验观测样本拟合热加工动力学参数，返回 (新 profile, 拟合指标)。

    样本字段：mode, temp_c, duration_s, thickness_mm, water, surface_oil,
    initial_done, observed_maillard / observed_water_loss / observed_burnt / observed_done。
    """
    sample_list = list(samples)
    if len(sample_list) < 2:
        raise ValueError("标定至少需要 2 个观测样本")
    base_name = base or _ACTIVE_NAME
    data = copy.deepcopy(get_profile(base_name).data)
    bases = [_sample_basis(s, data) for s in sample_list]

    metrics: dict[str, Any] = {"sample_count": len(sample_list), "fitted": []}

    # 1. 美拉德：ln(obs / base) = ln(k0) + ln(Q10) * (surf_temp - ref_c)/10
    m_xs, m_ys = [], []
    for s, b in zip(sample_list, bases):
        obs = s.get("observed_maillard")
        if obs is not None and float(obs) > 1e-6 and b["maillard_base"] > 1e-9:
            m_xs.append(b["maillard_x"])
            m_ys.append(math.log(float(obs) / b["maillard_base"]))
    if len(m_xs) >= 2:
        if max(m_xs) - min(m_xs) > 1e-6:
            slope, intercept, r2, rmse = _ols(m_xs, m_ys)
            q10 = clamp(math.exp(slope), 1.1, 4.0)
        else:
            intercept = sum(m_ys) / len(m_ys)
            q10 = float(data["maillard"]["q10"])
            r2, rmse = 1.0, 0.0
        k0 = clamp(math.exp(intercept), 1e-5, 0.05)
        data["maillard"]["k0"], data["maillard"]["q10"] = round(k0, 6), round(q10, 4)
        metrics["fitted"].append("maillard.k0/maillard.q10")
        metrics["maillard_fit"] = {
            "k0": round(k0, 6), "q10": round(q10, 4), "r2": round(r2, 4),
            "rmse_log": round(rmse, 4), "points": len(m_xs),
        }

    # 2. 水分蒸发：单参数 k0
    w_ys = []
    for s, b in zip(sample_list, bases):
        obs = s.get("observed_water_loss")
        if obs is not None and float(obs) > 1e-6 and b["water_base"] > 1e-9:
            w_ys.append(math.log(float(obs) / b["water_base"]))
    if w_ys:
        k0 = clamp(math.exp(sum(w_ys) / len(w_ys)), 1e-5, 0.05)
        data["water"]["k0"] = round(k0, 6)
        metrics["fitted"].append("water.k0")
        metrics["water_fit"] = {"k0": round(k0, 6), "points": len(w_ys)}

    # 3. 焦糊：ln(obs / base) = ln(k0) + ln(Q10) * (surf_temp - ref_c)/10
    b_xs, b_ys = [], []
    for s, b in zip(sample_list, bases):
        obs = s.get("observed_burnt")
        if obs is not None and float(obs) > 1e-6 and b["burnt_base"] > 1e-9:
            b_xs.append(b["burnt_x"])
            b_ys.append(math.log(float(obs) / b["burnt_base"]))
    if len(b_xs) >= 2:
        if max(b_xs) - min(b_xs) > 1e-6:
            slope, intercept, r2, rmse = _ols(b_xs, b_ys)
            q10 = clamp(math.exp(slope), 1.1, 4.0)
        else:
            intercept = sum(b_ys) / len(b_ys)
            q10 = float(data["burnt"]["q10"])
            r2, rmse = 1.0, 0.0
        k0 = clamp(math.exp(intercept), 1e-6, 0.05)
        data["burnt"]["k0"], data["burnt"]["q10"] = round(k0, 6), round(q10, 4)
        metrics["fitted"].append("burnt.k0/burnt.q10")
        metrics["burnt_fit"] = {"k0": round(k0, 6), "q10": round(q10, 4), "r2": round(r2, 4), "points": len(b_xs)}

    # 4. 熟化：按 mode 分别缩放 done_k
    done_ratios: dict[str, list[float]] = {}
    for s, b in zip(sample_list, bases):
        obs = s.get("observed_done")
        if obs is not None and float(obs) > 1e-4 and b["done_base"] > 1e-9:
            done_ratios.setdefault(b["mode"], []).append(float(obs) / b["done_base"])
    if done_ratios:
        for mode, ratios in done_ratios.items():
            scale = clamp(sum(ratios) / len(ratios), 0.2, 5.0)
            data["modes"][mode]["done_k"] = round(float(data["modes"][mode]["done_k"]) * scale, 6)
        metrics["fitted"].append("modes[*].done_k")
        metrics["done_fit"] = {m: round(sum(v) / len(v), 4) for m, v in done_ratios.items()}

    if not metrics["fitted"]:
        raise ValueError("样本中未包含任何可拟合的观测量（observed_*）")

    data.update({
        "name_zh": f"拟合标定 · {name}",
        "source_type": source_type,
        "reference": reference,
        "calibration_date": sample_list[0].get("measured_at"),
        "sample_count": len(sample_list),
        "fit_metrics": metrics,
    })
    profile = CalibrationProfile(name, data)
    register_profile(profile)
    metrics["profile"] = name
    return profile, metrics
