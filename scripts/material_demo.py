"""Generate paired material comparisons: python scripts/material_demo.py out.html."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sfol.state import load_ingredients
from sfol.timing import solve_chain

KEYS = ("pork", "beef", "chicken_breast", "tofu", "potato", "carrot")
METHODS = (("PanFry", "煎制"), ("StirFry_high", "爆炒"))
MASS_G, THICKNESS_MM, TEMP_C, POWER_W = 200, 6, 180, 1800


def cases():
    specs = load_ingredients()
    for key in KEYS:
        for symbol, method in METHODS:
            raw = [
                dict(symbol="Slice", ingredients=[key], params=dict(shape="slice", thickness_mm=THICKNESS_MM)),
                dict(symbol=symbol, ingredients=[key], params=dict(temp_c=TEMP_C)),
            ]
            solved = solve_chain([key], raw, masses={key: MASS_G}, power_w=POWER_W)
            if solved is None:
                raise RuntimeError(f"No solution for {key} / {symbol}")
            calls, timing = solved
            duration = timing["stages"][0]["seconds"]
            yield dict(name=f"{specs[key].name_zh} · {method} {duration} 秒", ingredients=[key], calls=calls, masses={key: MASS_G})


# Reuse the production renderer. Only the comparison controls are demo-specific.
COMPARE = """
<script>
const pairBar = document.createElement('section');
pairBar.id = 'material-pair';
document.querySelector('#plate-view').before(pairBar);
document.querySelector('h1').textContent = document.title = '切面与火候 · 模拟对照';
async function compareMaterial(){
    await foodLab.ready;
    const i = menu.selectedIndex - menu.selectedIndex % 2;
    pairBar.replaceChildren();
    for (const [index, stage, title] of [[i,1,'切片'],[i,3,'煎制'],[i+1,3,'爆炒']]){
        const row = rows[index], btn = document.createElement('button');
        const pic = document.createElement('canvas');
        pic.width = 480; pic.height = 384;
        foodLab.draw(pic, row.traces, stage, null, assays);
        btn.append(pic, stage===1 ? title : title+' '+row.traces[1].params.duration_s+' 秒');
        btn.onclick = async () => {
            if (stage===3 && menu.selectedIndex!==index) {
                menu.selectedIndex=index;
                await menu.onchange();
            }
            document.querySelectorAll('.pd-steps button')[stage].click();
        };
        pairBar.append(btn);
    }
}
menu.addEventListener('change',compareMaterial);
compareMaterial();
</script>"""


def render(output):
    with tempfile.TemporaryDirectory() as temp:
        data = Path(temp) / "material.json"
        data.write_text(json.dumps([{"output": list(cases())}]), encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "scripts/visual_demo.py"), str(data), str(output)], check=True)
    html = output.read_text(encoding="utf-8")
    info = f"""<p style="font-size:14px;color:#c1cebe;line-height:1.6">每份 {MASS_G} 克 · 切片 {THICKNESS_MM} 毫米 · 标称 {TEMP_C}°C · 功率 {POWER_W} W<br>同一食材按相同模拟熟度目标求时。点击切面或成品可放大查看。</p>"""
    style = """
#material-pair{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-bottom:16px}
#material-pair button{padding:0 0 8px;cursor:pointer;font:14px sans-serif;color:#f7d8ac;border:1px solid #48533e;background:#202820;border-radius:12px;overflow:hidden}
#material-pair button:hover{border-color:#f7d8ac}
#material-pair canvas{display:block;width:100%;margin-bottom:8px}
"""
    html = html.replace("</style>", style + "</style>", 1).replace("</header>", "</header>" + info, 1)
    output.write_text(html.replace("</html>", COMPARE + "</html>", 1), encoding="utf-8")


if __name__ == "__main__":
    render(Path(sys.argv[1]))
