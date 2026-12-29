"""python scripts/visual_demo.py input.json output.html"""
import base64,json,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from sfol.engine import execute_chain
from sfol.assays import load_assays
from sfol.state import load_ingredients
web=root/'web'
rows=[]
for d in json.loads(Path(sys.argv[1]).read_text()):
    for r in d['output']:
        res=execute_chain(r['ingredients'],r['calls'],strict=True,masses=r.get('masses'))
        rows.append(dict(name=r['name'],traces=[t.as_dict() for t in res.traces]))
specs={k:dict(name_zh=v.name_zh) for k,v in load_ingredients().items()}
assays={k:dict(fat_g=a.fat_g,protein_g=a.protein_g) for k,a in load_assays().items()}
atlas=['data:image/webp;base64,'+base64.b64encode((web/f'scripts/{i}.webp').read_bytes()).decode() for i in 'ab']
html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>食材到装盘 · SFOL</title><style>
*{box-sizing:border-box}body{margin:0 auto;padding:24px 14px 40px;max-width:1150px;background:#101611;color:#faf3e6;font-family:system-ui,sans-serif}
header{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:0 0 18px}
h1{font:700 27px "Noto Serif SC",serif;margin:0}select{max-width:100%;padding:12px;border:1px solid #718276;border-radius:10px;color:#faf3e6;background:#243027;font-size:16px}
footer{color:#a7b2a1;font-size:13px;margin:18px 4px;line-height:1.75}
"""+(web/'styles/plate.css').read_text()+"""</style><header><h1>食材到装盘</h1><select aria-label="切换候选菜品"></select></header>
<section id="plate-view"></section><footer>点击工序看中间状态，切换候选比较做法。原料图与程序绘制的切面共同合成装盘效果。熟度为模型指标，不能用来判断食品安全。</footer><script>window.atlasData="""+json.dumps(atlas)+';\n'+(web/'scripts/material.js').read_text()+';\n'+(web/'scripts/plate.js').read_text()+'\nconst [rows,specs,assays]='+json.dumps([rows,specs,assays],ensure_ascii=False).replace('<','\\u003c')+""";
const menu=document.querySelector('select');
rows.forEach((r,i)=>menu.add(new Option(String(i+1).padStart(2,'0')+'　'+r.name,i)));
menu.selectedIndex=Math.max(0,rows.findIndex(r=>r.traces[0].before.shrimp));
menu.onchange=()=>foodLab.mount(document.querySelector('#plate-view'),{...rows[menu.selectedIndex],specs,assays});menu.onchange()
</script></html>"""
Path(sys.argv[2]).write_text(html)
