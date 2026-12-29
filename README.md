# SFOL v0.2 · 炒菜学算子库

把「炒」建模为可控状态变换：`s₀ ── P ∘ C ∘ S ∘ M ──> s_final ── 𝓔 ──> Score`。

核心引擎为纯 Python 3.11 标准库实现，HTTP 层使用 FastAPI，工作台为原生 HTML/CSS/JS。

## 快速启动

```bash
# 解压 zip 后进入目录（或直接在本仓库目录执行）
cd sfol
python3.11 -m pip install -r requirements.txt  # 首次运行安装 fastapi / uvicorn / pytest / httpx
bash start.sh                                    # 一键启动（等价于 uvicorn sfol.api:app）
# 或手动：python3.11 -m uvicorn sfol.api:app --host 0.0.0.0 --port 8000
# 打开 http://localhost:8000 （或 http://127.0.0.1:8000）
```

提示：后台服务在沙箱长时间休眠后可能退出；页面提示「引擎未连接」时，重新执行 `bash start.sh` 即可恢复。

CLI 最小示例（生成「剁椒滑肉豆腐」并输出归因）：

```bash
python3.11 scripts/demo.py
```

运行测试：

```bash
python3.11 -m pytest -q
```

## v0.2 新增能力

| 模块 | 能力 | 诚实边界 |
|---|---|---|
| `sfol/assays.py` | 67 种家常食材水分/蛋白质/脂肪/碳水/钠与参考份量；水分一致性校验；实测水分锚定；`/api/assays/import` 导入真实批次数据 | 内置条目为文献区间 `literature` 或估算 `estimated`，非实验室实测 `measured` |
| `sfol/calibration.py` | 可插拔动力学 profile；`/api/calibration/select` 切换；`/api/calibration/fit` 从观测样本最小二乘拟合 `k0`/`Q10` 并注册 | 默认 `v0.1_baseline` 保留机理先验；`v0.2_sensitivity` 明示为灵敏度情景 |
| `sfol/standards.py` | 7 种味型标准配比（主料 200g 基准）、糖酸比、单份钠目标、感官区间与偏离检测 | `standard_status=draft_reference`，尚未经感官盲测标准化 |
| `sfol/nutrition.py` | 单份钠/脂肪/热量估算、4 档饮食预设、偏好权重、低钠/低脂软扣分与严格剪枝、定向营养修复 | 营养值为基于文献库与算子参数的估算，非实验室实测 |

使用示例：

```bash
# 低钠严格剪枝生成（钠 ≤ 600mg/份）
curl -s -X POST http://127.0.0.1:8000/api/generate \
  -H 'Content-Type: application/json' \
  -d '{"core_ingredients":["bok_choy","egg"],"template":"qingchao","profile":{"diet":"low_sodium","strict_nutrition":true}}'

# 用观测样本拟合美拉德 k0 / Q10（线性化最小二乘）
curl -s -X POST http://127.0.0.1:8000/api/calibration/fit \
  -H 'Content-Type: application/json' \
  -d '{"name":"lab_batch_01","samples":[{"mode":"high","temp_c":160,"duration_s":40,"thickness_mm":8,"water":0.72,"observed_maillard":0.03},...]}'
```

## 目录结构

```
sfol/
├── ARCHITECTURE.md          # 架构设计、模块边界、数据模型、API 契约、权衡与边界
├── pyproject.toml
├── sfol/
│   ├── state.py             # 状态向量 / 风味向量 / LAB / 数据加载
│   ├── assays.py            # 食材实测/文献库与水分锚定（v0.2）
│   ├── calibration.py       # 动力学 profile 与观测拟合（v0.2）
│   ├── standards.py         # 味型标准比例与偏离检测（v0.2）
│   ├── nutrition.py         # 个体化权重与低钠/低脂约束（v0.2）
│   ├── operators/           # P/C/S/M 算子实现与唯一注册表（20 个算子）
│   ├── data/                # 食材/检测/标定/味型/标准/菜谱 JSON 库
│   ├── engine.py            # 算子链执行、状态轨迹与单步差分
│   ├── constraints.py       # 三条硬约束剪枝
│   ├── scoring.py           # 色香味三通道评分、归因、新颖度、营养诊断
│   ├── generation.py        # 变异 / 杂交 / 风味编辑 + 定向迭代修复
│   └── api.py               # FastAPI 接口与静态工作台托管
├── web/                     # 工业实用风格交互工作台
├── scripts/demo.py          # CLI 示例
└── tests/                   # 单元、集成与 API 测试
```

## API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查、版本、算子/食材/标准数量与活动标定 |
| GET | `/api/ingredients` | 食材初始状态库 |
| GET | `/api/operators` | 算子目录与参数 |
| GET | `/api/templates` | 味型模板库 |
| GET | `/api/assays` | 食材实测/文献库、水分校验与来源统计 |
| POST | `/api/assays/import` | 导入真实批次检测数据（内存覆盖） |
| GET | `/api/calibration` | 动力学标定 profile 清单 |
| POST | `/api/calibration/select` | 切换活动标定 profile |
| POST | `/api/calibration/fit` | 观测样本拟合新标定 profile |
| GET | `/api/standards` | 味型标准化比例与感官区间 |
| GET | `/api/profile/defaults` | 个体化饮食预设与营养折算说明 |
| POST | `/api/evaluate` | 执行算子链并输出评分、轨迹、归因、诊断、营养 |
| POST | `/api/generate` | 纯原语组合搜索生成、剪枝、评分、修复后的新菜候选（支持 `compose/mutate/hybridize/edit/auto`） |
| POST | `/api/project` | 把食材与原语算子链投影成从头到尾的自然语言制作流程（勾选/随机食材生成后自动生成） |
| GET | `/api/demo` | 由原语生成器现场合成链并做时序/咸度扰动，展示初稿 vs 定向修复对比 |

## 前端设计定调

- **方向**：工业实用 Industrial / utilitarian —— 灶台计算实验台，高密度、等宽数字、发丝边框、角标括号。
- **字体**：`Bebas Neue`（展示字） + `IBM Plex Mono`（数据/算子） + `Noto Sans SC`（中文正文）。
- **配色**：暖近黑 `#100f0d` 主导，炭火橙 `#ff6b2c` 单一强调色；色/香/味/新颖度采用独立数据系列色。
- **记忆点**：横向「灶台算子链轨道」，点击任一节点查看该步对每个食材的熟度、水分、美拉德、光泽差分；v0.2 新增个体化配置、营养读数与标定溯源区。
- **动效**：一次编排入场序列（80ms 错峰）+ 评分条缓动；`prefers-reduced-motion: reduce` 下全部关闭。

## 已知限制

- 速率常数、味型比例、食材初始状态均为**显式标注来源的近似/文献值**，未标为 `measured` 的条目不可作为实验室实测宣称；通过导入与拟合接口可接入真实数据。
- 营养估算基于文献库与算子参数（用油/调料折算），非实验室化学检测；`cooking_oil_scale` 公开可配置。
- 新颖度基于纯原语序列结构分布（邻接反常度、热加工技法多样性、分合组结构）计算，不依赖预置菜谱库；不预置硬编码菜谱，所有候选从 P/C/S/M 原语合成搜索。

## 家常食材与纯原语组合

- 食材库覆盖 **67 种高频家常食材/辅料**（肉禽、水产、豆制品、叶菜/瓜果/根茎、菌菇、蛋与常用辅料），不含冷门食材；前端支持食材名搜索与「随机挑 2–3 种家常食材并生成」。
- 生成器完全从注册的 P/C/S/M **算子原语**随机合成与局部进化（参数扰动、厚度²-时间耦合、原语替换与链段交叉），已移除 `data/recipes.json` 预置菜谱与 `/api/recipes` 接口。

## 第五阶段 · 原料、切面与装盘

启动工作台后加载示例或生成候选，点击原料、工序、装盘按钮查看各阶段，支持保存 PNG。原料素材来自两张生成的透明图集。土豆、红薯、胡萝卜、白萝卜、南瓜、山药、茄子、西葫芦、黄瓜、嫩豆腐和老豆腐的切面由 Canvas 绘制。其余食材使用图集或 LAB 色块。切片、切条与切丁通过几何轮廓、厚度和侧面区分，失水、熟度、油脂、光泽、褐变和焦化影响视觉。纹理和片数为示意，非实拍或真实质量守恒模型。不可依此判断食品安全。

生成无需联网即可查看的 27 组对照：

```bash
python scripts/cut_demo.py cuts.html
```

每组按单一食材 200 克、最短边 6 毫米、名义功率 1800 W 求解。土豆、胡萝卜、嫩豆腐分别采用切片、切条、切丁，再煎制、爆炒或复炸。复炸显示两段标称加热时间之和。长条通过 Slice 的 shape=strip 指定。选时为实验近似，未经过实物标定。

调用 /api/generate 可传 solve_time=true 启用实验选时，并传 seed 固定采样。默认保留原版选时。要从生成结果批量导出离线演示，使用 `python scripts/visual_demo.py input.json output.html`，输入为 JSON 数组，每项的 output 为候选数组，候选包含 name、ingredients 和 calls。

## 第六阶段 · 切面材质与肉类形变

用 `python scripts/material_demo.py material.html` 生成离线材质对照页。在线工作台与离线页共用 `web/scripts/material.js`。渲染层读取算子执行轨迹及食材库的脂肪、蛋白质参考值，绘制切面纹理。依赖方向是热学模拟到视觉展示，图像不会反向影响求解、评价或营养计算。

在原有 11 种植物及豆制品切面上增加组织、孔隙或籽粒细节。切片、切条或切丁的猪里脊、猪梅花肉、五花肉、牛里脊、肥牛卷、鸡胸肉（两种条目）和鸡腿肉使用不规则轮廓、生熟色过渡及肌理。未切配食材与其他类别继续使用图集或色块。以上均为材质示意，纹理、脂肪分布及颜色未经实测标定，不能用于判断食品安全。

## 007.1 · 统一食材批次

`execute_chain(keys, calls, masses={"potato": 200})` 支持按食材键指定投料克重（大于 0、至多 10000 克）。缺省使用食材库参考份量。通过 `result.entities["potato"]` 读取批次，其 `state` 与 `result.final_states["potato"]` 指向同一对象。`iter_pieces()` 按需返回共享状态的均质切片视图。重复切配用最新形状和厚度重新估算整批件数，尚未逐件模拟温度或位置。

`/api/evaluate` 的 `final_states[食材键].entity` 及各步 `before/after` 中同一路径包含投料克重、来源、切配步骤、形状、标称尺寸、估算件数和每 100 克的物性参考值。未切配时按一批处理。切后按长方体比例和假设密度 1 克/立方厘米估算件数，每件均分投料质量。界面展示估算数量，图中件数仅示意。出水、吸油后实际成品重量仍未知。

选时与渲染共享批次形状和成分。渲染旧轨迹时回退到算子和食材库。`solve_chain` 与 `execute_chain` 均需传入同一 `masses` 字典，离线导出支持在每个候选上附带该字段。已有热加工参数原样回放，若改投料量应重新求解。当前仅评价（`/api/evaluate` 与 `evaluate_recipe`）、`solve_chain` 和 `execute_chain` 支持覆写投料克重。例如评价请求加入 `"masses":{"potato":200}` 可让该批次快照与营养估算采用相同克重。自动生成和制作流程投影仍按参考份量执行。
