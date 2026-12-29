"""Run from a clean checkout: python scripts/entity_audit.py."""
import json
from math import fsum, isclose
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.cut_demo import cases
from sfol.assays import load_assays
from sfol.engine import execute_chain
from sfol.state import load_ingredients


# SFOL 006, cb9332b, default calibration, 200 g portions, 6 mm.
# Order within a row: pan, high, double fry; each slice, strip, dice.
REFERENCE = {
    "potato": [98, 77, 64, 54, 42, 35, 54, 42, 36],
    "carrot": [107, 84, 70, 59, 46, 38, 63, 49, 40],
    "tofu": [106, 82, 69, 58, 45, 38, 60, 47, 40],
}


def audit():
    keys = list(load_ingredients())
    assays = load_assays()
    start = execute_chain(keys, [], strict=True)
    for k in keys:
        e = start.entities[k]
        if not (e.state is start.final_states[k] and e.assay is assays[k]
                and e.shape == "whole" and e.mass_g == assays[k].serving_g):
            raise AssertionError(("initialization", k))
    seconds = {k: [] for k in REFERENCE}
    shapes = set()
    errors = []
    for row in cases():
        key, = row["ingredients"]
        r = execute_chain([key], row["calls"], strict=True, masses={key: 200})
        e = r.entities[key]
        first, hot = r.traces
        params = hot.params
        seconds[key].append(params["duration_s"] if "duration_s" in params
                            else params["t1_s"] + params["t2_s"])
        shapes.add(e.shape)
        total = fsum(piece.mass_g for piece in e.iter_pieces())
        errors.append(abs(total - 200))
        if not (isclose(total, 200, abs_tol=1e-10, rel_tol=0)
                and first.after == hot.before and e.state.done >= .58
                and hot.after[key]["entity"]["shape"] == e.shape):
            raise AssertionError(row["name"])
    if seconds != REFERENCE or shapes != {"slice", "strip", "dice"}:
        raise AssertionError((seconds, shapes))
    return dict(initialized=len(keys), cut_shapes=sorted(shapes),
                thermal_replays=len(errors), max_input_mass_error_g=max(errors),
                baseline="cb9332b", unchanged_seconds=seconds)


if __name__ == "__main__":
    print(json.dumps(audit(), ensure_ascii=False, indent=2))
