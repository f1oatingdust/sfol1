# SFOL v0.2 项目架构设计

> 炒菜学算子库（Stir-Fry Operator Library）：把「炒」建模为可控状态变换，实现算子注册、轨迹执行、可行性剪枝、色香味评分、新菜生成，以及 v0.2 的实测/文献库、参数标定、味型标准与个体化营养约束。

## 1. 项目启动信息

| 项 | 内容 |
|---|---|
| 项目类型 | 计算引擎库 + HTTP API + 单页实验工作台 |
| 终极功能 | 给定食材集合、目标味型与个体化约束，在算子空间中搜索、剪枝、评分并迭代输出可解释的新菜候选 |
| 技术栈 | Python 3.11（核心引擎，零第三方依赖）、FastAPI/Uvicorn（HTTP 层）、原生 HTML/CSS/JS（工作台）、pytest（测试） |
| 运行环境 | Linux / Python ≥3.10；静态 JSON 数据文件，无数据库 |
| 约束 | 引擎层纯函数化、状态可深拷贝、每次算子调用可归因；不引入外部 ML 模型 |
| In scope | 状态向量、P/C/S/M 算子、三条硬约束、三通道评分与归因、变异/杂交/风味编辑、迭代修复、食材实测/文献库、算子参数标定与拟合、味型比例标准、个体化权重与低钠/低脂约束、API、工作台 |
| Out of scope | 实验室实测批次数据生产、分子动力学仿真、用户账号与持久化数据库（见 §8 边界） |

## 2. 核心数据流与模块边界

```
食材初始状态 s_i^0 ──[P 预处理]──> s_i^P ──[C 热加工]──> s_i^C ──[S 调味]──> s_i^S ──[M 修饰]──> s_final
       ▲                              ▲                                                              │
       │ assays.py 水分锚定            │ calibration.py 活动 profile 速率常数                          │
       │                                                                                              ▼
       └────────────── 每步写入 StepTrace（前态/后态/归因增量） ──────────────> Score = w·E + λ·100·Novelty − 营养扣分
                                                                                                       ▲
                                                          standards.py 比例标准 + nutrition.py 个体化权重/上限
```

依赖方向严格单向无环：

```
data/*.json ──> state.py ──> assays.py ──> engine.py ──> constraints.py
                   │             │                            │
                   │             └──> nutrition.py <──────────┤
                   │                     │                    ▼
                   └──> calibration.py ──> operators/*     scoring.py ──> generation.py ──> api.py ──> web/
                                                                ▲
                                                          standards.py
```

| 模块 | 唯一职责 | 数据归属 |
|---|---|---|
| `sfol/state.py` | `FoodState` / `FlavorVector` / `LAB` / `Texture` 定义；食材与味型模板的唯一加载入口 | `data/ingredients.json`、`data/flavor_templates.json` |
| `sfol/assays.py` | 食材水分/宏量营养素/钠的实测与文献库、水分一致性校验、实测锚定、批次导入 | `data/ingredient_assays.json` + 内存覆盖层 |
| `sfol/calibration.py` | 动力学 profile 注册表、活动 profile 切换、观测样本对数线性化最小二乘拟合 | `data/calibration.json` + 内存 profile 注册表 |
| `sfol/operators/base.py` | 算子抽象、`OperatorContext`、参数校验、时间步进积分器 | 算子执行协议 |
| `sfol/operators/{preprocess,thermal,seasoning,finish}.py` | P / C / S / M 四族算子的状态转移函数；`thermal.py` 从活动 profile 读取速率常数 | 各算子动力学参数 |
| `sfol/operators/registry.py` | 算子唯一注册表、符号查询、类别枚举 | 算子名 → 实现映射 |
| `sfol/engine.py` | 算子链执行、多食材时间线并行推进、StepTrace 轨迹采集、实测水分锚定开关 | 执行轨迹 |
| `sfol/constraints.py` | 热力学兼容、水分兼容、时序偏序三条硬约束剪枝 | 偏序规则表 |
| `sfol/standards.py` | 味型标准配比查询、`Sauce.ratio` 偏离检测、成品感官区间校验 | `data/flavor_standards.json` |
| `sfol/nutrition.py` | 单份钠/脂肪/热量估算、饮食预设、偏好权重解析、软性扣分与诊断 | 饮食预设与调料钠密度表 |
| `sfol/projection.py` | 算子链 → 自然语言制作流程（按厨房五阶段重排、备料克数、参数/参考用时、火候要点与可复制文本） | 参数词典与阶段映射 |
| `sfol/scoring.py` | 色/香/味三通道评分、能量聚合、算子归因、新颖度、营养与标准诊断 | 评分权重与归因 |
| `sfol/generation.py` | 纯原语语法采样 + 局部进化（参数扰动、厚度²-时间耦合、原语替换、合成链交叉）、硬约束剪枝、定向迭代修复 | 算子注册表、食材类别与味型目标（**无预置菜谱依赖**） |
| `sfol/api.py` | FastAPI HTTP 契约、静态工作台托管 | 请求/响应 schema |
| `web/` | 工业实用风格交互工作台，只消费 API | 无状态 |

模块边界审查：依赖无环；跨模块只通过公开函数/类调用；每个数据实体唯一归属；术语统一（`FoodState`、`OperatorCall`、`StepTrace`、`ScoreReport`、`NutritionProfile`）。

## 3. 核心数据模型

### 3.1 状态向量 `FoodState`

| 字段 | 类型/值域 | 含义 |
|---|---|---|
| `done` | `float ∈ [0,1]` | 熟度：0 生，1 过熟 |
| `water` | `float ∈ [0,1]` | 自由水含量 |
| `surface_temp` | `float` (°C) | 表面温度，初始 20°C |
| `texture` | `(hardness, springiness) ∈ [0,1]²` | 质构二维向量，标签由其派生 |
| `color` | `(L, a, b)` LAB | 色泽 |
| `flavor` | `FlavorVector` | 七味（咸/鲜/甜/酸/苦/辣/麻）+ 香气前体/脂溶香 + 异味（焦糊/腥/酸败） |
| `thickness_mm` | `float` | 特征尺寸，由 P 算子更新，直接决定 C 算子有效时长 |
| `surface_oil` / `gloss` | `float ∈ [0,1]` | 表面挂油与光泽度 |
| `color_uniformity` | `float ∈ [0,1]` | 表面色泽均匀度（煎制不均会拉低） |

`FlavorVector` 的维度固定为：
`taste = {salty, umami, sweet, sour, bitter, spicy, numbing}`、
`aroma = {aromatic, maillard, fermented, volatile}`、
`off = {burnt, fishy, rancid}`，全部 `∈ [0,1]`。

### 3.2 算子调用 `OperatorCall`

```json
{"symbol": "PanFry", "ingredients": ["tofu"], "params": {"temp_c": 180, "duration_s": 120}, "phase": "C"}
```

`phase` ∈ `{P, C, S, M}`；`ingredients` 为空表示作用于全锅体系（如 `Aromatics`、`Sauce`、`Thicken`）。

### 3.3 轨迹 `StepTrace`

每执行一个算子记录：`step`、`symbol`、`ingredients`、`params`、`before`（各食材状态快照）、`after`、`delta`（关键标量差）、`notes`。

### 3.4 评分报告 `ScoreReport`

```json
{
  "total": 82.4,
  "channels": {"color": 78.1, "aroma": 85.0, "taste": 84.2},
  "novelty": 0.71,
  "attribution": [{"symbol": "PanFry", "color": -6.2, "aroma": 3.1, "taste": 0.4}],
  "diagnosis": ["色通道：豆腐煎制均匀度偏低", "味通道：肉片底味偏淡"],
  "nutrition": {"sodium_mg": 939.1, "fat_g": 18.7, "calories_kcal": 412.0, "compliant": true},
  "profile": {"diet": "balanced", "strict_nutrition": false, "cooking_oil_scale": 1.0}
}
```

`nutrition` / `profile` 仅在请求携带 `profile` 时出现，保证 v0.1 响应向后兼容。

### 3.5 v0.2 新增实体

| 实体 | 字段要点 | 归属 |
|---|---|---|
| `IngredientAssay` | `source_type`(literature/estimated/measured)、`reference`、`batch_id`、`moisture_pct`/`moisture_range`、`protein_g`/`fat_g`/`carb_g`/`sodium_mg`(每100g)、`serving_g`、`confidence` | `assays.py` |
| `CalibrationProfile` | `dt_s`、`maillard(k0,ref_c,q10)`、`done(ref_c_span,water_relief,saturation)`、`water(k0,ref_c,span_c,base_ratio)`、`burnt(k0,ref_c,q10)`、`thermal`、`modes[6]`、`source_type`、`fit_metrics` | `calibration.py` |
| `FlavorStandard` | `ingredients_g`(主料 200g 基准)、`sauce_ratio`、`sugar_acid_ratio`、`sodium_mg_per_serving`、`tolerance`、`sensory_ranges`、`standard_status` | `standards.py` |
| `NutritionProfile` | `diet`、`sodium_limit_mg`、`fat_limit_g`、`calorie_limit_kcal`、`weights`、`emphasize`/`deemphasize`、`strict_nutrition`、`cooking_oil_scale` | `nutrition.py` |
| `NutritionReport` | `sodium_mg`、`fat_g`、`calories_kcal`、`protein_g`、`limits`、`compliant`、`violations`、`breakdown` | `nutrition.py` |

## 4. 算子契约（v0.2 注册清单）

| 类别 | 符号 | 核心参数 | 主要状态转移 |
|---|---|---|---|
| P | `Slice` | `thickness_mm` | 厚度↓，比表面积↑，热传导时间 `∝ thickness²` |
| P | `Dice` | `size_mm` | 厚度↓，颗粒感↑（硬度/弹性微调） |
| P | `Marinate` | `salt_pct, starch_pct, time_min, tenderizer` | 渗透压脱水 + 盐溶蛋白保水 + 酶嫩化，注入底味 |
| P | `Blanch` | `temp_c, duration_s` | 灭酶护色、去腥、预熟化，水分略升 |
| P | `Coat` | `starch_pct, egg, oil` | 表面保护层，减少水分流失，提升滑嫩 |
| P | `Dust` | `starch_pct` | 表面干燥，促进美拉德/焦化 |
| P | `Beat` | `duration_s` | 蛋液打散，均匀度↑ |
| C | `StirFry_high` | `temp_c, duration_s, toss_hz` | 高温油介质，美拉德 + 快蒸发，维持脆感 |
| C | `StirFry_slide` | `temp_c, duration_s` | 中温上浆，蛋白凝固、低美拉德、高保水滑嫩 |
| C | `StirFry_dry` | `temp_c, duration_s` | 少油脱水为主，质构变韧/干香 |
| C | `PanFry` | `temp_c, duration_s, contact` | 单面接触局部美拉德，表面焦化、均匀度下降 |
| C | `DoubleFry` | `t1_c, t1_s, t2_c, t2_s` | 先熟化后脆化，外壳脆内部多汁 |
| S | `Base` | `salt, soy, wine` | 咸/鲜/去腥，时机：腌制或下锅前 |
| S | `Aromatics` | `kinds, temp_c, duration_s, oil_g` | 脂溶性香气释放，时机：油热后主料前 |
| S | `Sauce` | `kind, concentration, ratio` | 复合味注入，时机：主料断生后收汁前 |
| S | `Finish` | `kind` | 挥发性香气保留，时机：出锅前数秒 |
| S | `Thicken` | `starch_pct, temp_c` | 粘度↑风味挂附↑，需沸腾且体系有自由水 |
| M | `OilFinish` | `oil_type, amount` | 光泽度↑，脂溶香↑ |
| M | `DustFinish` | `kind` | 表面香气浓度↑，视觉颗粒感 |
| M | `Plate` | `base` | 吸收多余汁液，影响色泽对比与均匀度 |

**非线性动力学**：热加工采用固定步长积分（默认 `dt_s = 0.25 s`，由活动 profile 提供）。美拉德速率 `k_m = k0 · Q10^((T_surf - 160)/10)`（默认 `Q10 = 2.0`，可由观测样本拟合），水分蒸发 `k_w ∝ (T - 100)_+ · 比表面积 / thickness`，蛋白质过熟 `k_d ∝ 2^((T - 150)/22)`。厚度进入分母，使 P 与 C 强耦合。

## 5. 可行性剪枝与评分

### 5.1 三条硬约束（任一违反即剔除）

1. **热力学兼容**：目标轮廓要求焦香维度 > 0.55 时，同一食材不得使用 `StirFry_slide`；要求滑嫩（`springiness > 0.7`）时不得使用 `StirFry_dry` / `DoubleFry`。
2. **水分兼容**：`Thicken` 要求执行前体系平均自由水 `≥ 0.18`；否则判无效，需补液或改用 `Sauce` 收汁。
3. **时序偏序**：`Aromatics < 主料 C 算子 < Sauce < Thicken < Finish`，`Base` 早于 `Aromatics`，`M` 类算子位于链尾。拓扑排序违反偏序即剔除。

v0.2 新增可选的**营养硬约束**：`profile.strict_nutrition = True` 时，`NutritionReport.compliant = False` 的候选在生成阶段直接剪枝。

### 5.2 评分函数

- 色：`E_color = 100·exp(-ΔE/24) · (0.60 + 0.40·uniformity) · (0.85 + 0.30·gloss_fit)`。
- 香：`E_aroma = 100·(0.40·cos + 0.35·强度贴合 + 0.25·覆盖度) - 45·off_penalty - FinishPenalty`。
- 味：`E_taste = 100·(0.45·cos + 0.35·强度贴合 + 0.15·layer_score + 0.05·aftertaste)`；夹生或过熟额外降权 0.85。
- 权重：`w` 由 `resolve_weights(template, profile)` 决定：默认取味型模板权重；饮食模式与 `emphasize/deemphasize` 在其上叠加修正，显式 `profile.weights` 优先级最高。
- 聚合：`Score = max(0, w·(E_color, E_aroma, E_taste) + λ·(100·Novelty) − 8·|violations| − nutrition_penalty)`；默认 `λ = 0.15`，`Novelty ∈ [0,1]` 基于纯原语序列结构分布（邻接反常度、热加工技法多样性与分合组结构）计算，不比对任何预置菜谱；`nutrition_penalty` 在非严格模式下按超限比例扣分（封顶 25 分），严格模式下由剪枝处理。

### 5.3 归因与诊断

每个算子对三通道的增量贡献通过「执行前评分 − 执行后评分」逐通道差分计算。v0.2 在诊断中追加两类可解释信息：
- 营养诊断：按超限维度给出具体算子修改建议（下调 `Marinate.salt_pct`、去掉 `Sauce.ratio.soy`、改 `StirFry_dry` 少油等）。
- 标准配比诊断：当 `Sauce.ratio` 相对味型标准的最大偏离超过容差时，列出偏高/缺失的配比键。

## 6. 生成算法（纯原语组合，无预置硬编码菜谱）

| 模式值 | 操作 | 实现 |
|---|---|---|
| `compose` / `auto` | 按食材类别与味型热力学边界，从 P/C/S/M 原语随机采样操作、目标分组与连续参数，结合局部进化与链段交叉 | `_synthesize_primitives()` |
| `mutate` | 对合成原语链做参数扰动（含 Slice 厚度²→热加工时间缩放）或替换/增删单个 P/C 原语 | `_mutate_primitives()` |
| `hybridize` | 两条**现场原语合成链**在 C/S 边界交换尾段后拓扑重排（非预置菜谱杂交） | `_crossover()` |
| `edit` | 固定合成链骨架，重采样 Sauce 浓度、Thicken 与 Finish 等 S/M 调味原语 | `_mutate_primitives(mode="edit")` |

统一流程：`候选生成 → 硬约束剪枝 → 评分与归因 → 定向迭代修复（≤3 轮，含低钠/低脂修复，链签名含参数）→ 营养硬约束剪枝 → 排序输出 Top-N`。

## 7. HTTP API 契约

| 方法 | 路径 | 输入 | 输出 |
|---|---|---|---|
| GET | `/api/health` | — | `{"status":"ok","version":"0.2.0","operators":20,"assays":67,"standards":7,"calibration":"v0.1_baseline"}` |
| GET | `/api/ingredients` | — | 食材初始状态库 |
| GET | `/api/operators` | — | 算子清单（符号、类别、参数、适用食材） |
| GET | `/api/templates` | — | 味型模板库 |
| GET | `/api/assays` | — | 食材实测/文献库、水分一致性校验与来源统计 |
| POST | `/api/assays/import` | `{"items": {...}}` | 导入真实批次检测数据（仅内存覆盖，不写磁盘） |
| GET | `/api/calibration` | — | 标定 profile 清单、活动 profile 与拟合说明 |
| POST | `/api/calibration/select` | `{"profile": "..."}` | 切换活动 profile（进程内生效） |
| POST | `/api/calibration/fit` | `{"name","samples","base","source_type","reference","activate"}` | 观测拟合新 profile 与拟合指标（R²/RMSE/参数） |
| GET | `/api/standards` | — | 味型标准化比例库与感官区间 |
| GET | `/api/profile/defaults` | — | 饮食预设、营养上限与用油折算说明 |
| POST | `/api/evaluate` | `{"name","ingredients","calls","template","weights","lambda","profile","use_assays"}` | `ScoreReport`（含 nutrition）+ `traces` + `violations` + `final_states` |
| POST | `/api/generate` | `{"core_ingredients","template","mode","count","lambda","profile","use_assays"}` | 候选列表（含评分、营养、归因、算子链） |
| POST | `/api/project` | `{"name","ingredients","calls","template"}` | 自然语言制作流程（食材份量、五阶段步骤文本、参考用时、贴士、纯文本 `text`） |
| GET | `/api/demo` | — | 最小示例「剁椒滑肉豆腐」完整报告 |

错误统一返回 `{"detail": "..."}`，参数校验失败 422，非法算子/食材/profile 400。工作台静态资源由 `/` 托管。

## 8. 架构权衡与边界

| 决策 | 候选 | v0.2 选择理由 | 反选理由 / 撤销条件 |
|---|---|---|---|
| 引擎语言 | Python / TypeScript | Python 数值表达直观、零依赖可独立测试、FastAPI 成熟 | 若需浏览器端离线实时计算，可编译为 WASM 或移植 TS |
| 数据存储 | JSON 文件 / SQLite | 数据量小、需人工可读可版本化；实测导入层在内存覆盖 | 食材超过 500 种或需用户写入时迁移 SQLite |
| 动力学 | 解析近似步进 / 实测标定模型 | 已补可插拔 profile 与观测拟合入口（对数线性化 OLS），默认仍为机理先验 | 有实验室批次观测后经 `/api/calibration/fit` 拟合并写回 JSON 即可替换速率常数，接口不变 |
| 食材状态 | 文献区间锚定 / 实测批次 | 已补 67 种家常食材水分/营养素/钠与来源类型、校验与导入接口；`literature`/`estimated` 不冒充 `measured` | 拿到真实理化检测报告后经 `/api/assays/import` 覆盖 |
| 味型比例 | 经验模板 / 标准比例库 | 已补主料 200g 基准的克数、归一化 `sauce_ratio`、糖酸比、钠目标与偏离检测，`standard_status=draft_reference` | 感官盲测标准化后升级 `standard_status` |
| 评分 | 结构化向量 + 能量聚合 / 端到端神经网络 | 可解释归因是设计目标；v0.2 增加个体化权重与营养约束 | 有万级感官标注数据后可加学习式校准层 |

**v0.3 边界**：实验室批次实测数据生产、万级感官标注的学习式校准、持久化数据库与用户账号、分子动力学/传热仿真。v0.2 所有未标为 `measured` 的数值均显式标注来源类型，不伪装成实测。

## 9. Wave 执行与验证路径

| Wave | 内容 | 验证 |
|---|---|---|
| 1 | 架构文档、骨架、状态空间与数据文件 | `pytest tests/test_state.py` |
| 2 | P/C/S/M 算子与注册表、执行引擎 | `pytest tests/test_operators.py` |
| 3 | 剪枝、评分、生成与迭代修复 | `pytest tests/test_constraints.py test_scoring.py test_generation.py` |
| 4 | API、CLI 示例与前端工作台 | `pytest tests/test_api.py` + HTTP 响应体核验 + 浏览器加载检查 |
| 5 | 阴性对照、证据化收口、README 与清理 | 违反约束链必报 FAIL；全量测试与接口真检通过 |
| 6 | v0.2 实测库、标定、味型标准、个体化营养约束 | `pytest tests/test_v02.py` + 拟合参数恢复 + 低钠/低脂严格剪枝 + 浏览器 DOM/截图复检 |

## 10. 记忆与交接

项目记忆位于 `/workspace/sfol/.ai-memory/`，按日期记录决策与验证证据；`.codebuddy` 目录保持系统用途，不纳入交付物。
