"""Experimental, dimensionless thermal targets. Not a food safety model."""
from copy import deepcopy
from sfol.assays import load_assays
from sfol.engine import execute_chain
from sfol.operators.registry import get_operator
from sfol.operators.thermal import integrate_thermal
from sfol.state import load_ingredients, clamp

# Rectangular aspect ratios, relative to the smallest dimension.
ASPECT = {"slice": (1, 6, 8), "strip": (1, 1, 8), "dice": (1, 1, 1)}


def solve_chain(keys, calls, *, use_assays=False, masses=None,
                targets=None, power_w=1800., max_s=360):
    """Return a retimed copy and diagnostics, or None when no window is found."""
    specs, assays = load_ingredients(), load_assays()
    masses, targets = masses or {}, targets or {}
    if not 0 < power_w <= 50000 or not 1 <= max_s <= 600:
        raise ValueError("功率或时间上限越界")
    if set(masses.keys() | targets.keys()) - set(keys):
        raise ValueError("未知食材参数")
    chain = deepcopy(calls)
    for c in chain:
        c.setdefault("params", {})
        c.setdefault("ingredients", [])
        if set(c["ingredients"]) - set(keys):
            raise ValueError("算子包含未声明食材")
    hot = [i for i,c in enumerate(chain) if get_operator(c["symbol"]).phase == "C"]
    if not isinstance(max_s, int):
        raise ValueError("时间上限必须为整数秒")
    if not hot:
        return None
    active = {k for i in hot for k in chain[i]["ingredients"] or keys}
    if set(targets) - active or any(k not in active and specs[k].category not in ("调味料", "坚果") for k in keys):
        return None
    forms = {}
    for c in chain[:hot[0]]:
        if c["symbol"] in ("Slice", "Dice"):
            for k in c["ingredients"] or keys:
                forms[k] = c["params"].get("shape", "slice") if c["symbol"] == "Slice" else "dice"
    if any(v not in ASPECT for v in forms.values()) or any(c["symbol"] == "Slice" and c["params"].get("shape", "slice") not in ("slice", "strip") for c in chain):
        raise ValueError("未知几何形状")
    states = execute_chain(keys, chain[:hot[0]], strict=True, use_assays=use_assays).final_states
    initial = {k: st.water for k, st in states.items()}
    goals, loads = {}, {}
    for k in keys:
        a = assays[k]
        goal = targets.get(k, .82 if specs[k].category in ("肉类", "水产", "蛋类") else .58)
        mass = masses.get(k, a.serving_g)
        if not 0 < goal <= 1 or not 0 < mass <= 10000:
            raise ValueError("熟度目标或克重越界")
        goals[k] = goal
        # Nominal heat capacity (J/g/K), mixture proxy, not measured.
        cp = 1.6 + 2.58 * initial[k] + .004 * a.fat_g + .003 * a.protein_g
        loads[k] = mass * cp
    trace = []
    for pos, i in enumerate(hot):
        c = chain[i]
        group = c["ingredients"] or keys
        later = {k for j in hot[pos+1:] for k in (chain[j]["ingredients"] or keys)}
        op = get_operator(c["symbol"])
        p = op.resolve_params(c["params"])
        factors = {}
        for k in group:
            axes = ASPECT.get(forms.get(k))
            area = sum(1 / x for x in axes) if axes else 2.
            capacity = loads[k] / masses.get(k, assays[k].serving_g)
            load = sum(loads[x] for x in group) / power_w
            factors[k] = round(clamp((2 / area)**.5 * capacity / 3.6 * (1 + load*.4), .4, 4.), 6)
        c["params"]["time_factors"] = factors
        double = c["symbol"] == "DoubleFry"
        phases = [("fry1","t1_c","t1_s"), ("fry2","t2_c","t2_s")] if double else [(op.mode,"temp_c","duration_s")]
        for mode, temp, duration in phases:
            start = {k:states[k].flavor.get("maillard") for k in group}
            phase_oil = {k:states[k].surface_oil for k in group}
            for sec in range(1, min(max_s, 300 if mode == "fry2" else 600)+1):
                for k in group:
                    st = states[k]
                    integrate_thermal(st, p[temp], 1, mode, time_factor=factors[k], phase_oil=phase_oil[k],
                                      toss_hz=p.get("toss_hz",1), contact=p.get("contact","bottom"))
                    if st.water < initial[k]*.35 or st.flavor.get("burnt") > .32:
                        return None
                if mode == "fry2":
                    reached = all(states[k].flavor.get("maillard") >= min(1.,start[k]+.12) for k in group)
                else:
                    reached = all(states[k].done >= goals[k]*(.8 if k in later else 1.) for k in group)
                if reached:
                    break
            else:
                return None
            c["params"][duration] = sec
            trace.append(dict(step=i+1, mode=mode, seconds=sec,
                              done={k:round(states[k].done,4) for k in group}))
    # Replay full chain through the normal executor, including seasoning and operator validation.
    result = execute_chain(keys, chain, use_assays=use_assays)
    if result.violations or any(result.final_states[k].done + 1e-8 < goals[k] for k in active):
        return None
    return chain, dict(stages=trace, targets={k:goals[k] for k in keys if k in active},
                       model="experimental_v1")
