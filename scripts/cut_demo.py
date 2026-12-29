"""Generate controlled SFOL comparisons. Usage: python scripts/cut_demo.py out.html"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from sfol.state import load_ingredients
from sfol.timing import solve_chain


def cases():
    for key in ("potato", "carrot", "tofu"):
        for symbol, method in (("PanFry", "煎制"), ("StirFry_high", "爆炒"), ("DoubleFry", "复炸")):
            for shape, label in (("slice", "切片"), ("strip", "切条"), ("dice", "切丁")):
                cut = dict(symbol="Dice", params={"size_mm": 6}) if shape == "dice" else dict(
                    symbol="Slice", params={"thickness_mm": 6, "shape": shape})
                raw = [cut, dict(symbol=symbol, params={})]
                for call in raw:
                    call["ingredients"] = [key]
                result = solve_chain([key], raw, masses={key: 200})
                if result is None:
                    raise RuntimeError((key, symbol, shape))
                calls, timing = result
                seconds = sum(s["seconds"] for s in timing["stages"])
                yield dict(name=f"{load_ingredients()[key].name_zh} · {label} · {method} {seconds}秒",
                           ingredients=[key], calls=calls, masses={key: 200})


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        data = Path(temp) / "cuts.json"
        data.write_text(json.dumps([{"output": list(cases())}]), encoding="utf-8")
        subprocess.run([sys.executable, str(root / "scripts/visual_demo.py"), str(data), sys.argv[1]], check=True)
