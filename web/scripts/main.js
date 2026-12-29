/* SFOL 工作台：全部数据来自真实 HTTP 引擎，无本地模拟结果。 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = {
    ingredients: {},
    templates: {},
    operators: [],
    standards: {},
    calibration: null,
    assays: null,
    profileDefaults: null,
    ingQuery: "",
    workflowText: "",
    selected: new Set(["tofu", "pork", "duojiao"]),
    calls: [],
    ingredientsOfDish: [],
    template: "duojiao",
    evaluation: null,
    selectedStep: -1,
  };

  function buildProfile() {
    const sodium = $("sodium-limit").value.trim();
    const fat = $("fat-limit").value.trim();
    const emph = $("emphasize-select").value;
    return {
      diet: $("diet-select").value,
      sodium_limit_mg: sodium ? Number(sodium) : null,
      fat_limit_g: fat ? Number(fat) : null,
      emphasize: emph ? [emph] : [],
      strict_nutrition: $("strict-nutrition").checked,
    };
  }

  function useAssays() { return $("use-assays").checked; }

  const h = (value) =>
    String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");

  const fmt = (v, digits = 1) => (typeof v === "number" ? v.toFixed(digits) : "--");
  const signed = (v) => (v > 0 ? `+${fmt(v, 1)}` : fmt(v, 1));

  function toast(message) {
    const el = $("toast");
    el.textContent = message;
    el.hidden = false;
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => { el.hidden = true; }, 6000);
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    let body = null;
    try { body = await res.json(); } catch (_) { /* 非 JSON 响应 */ }
    if (!res.ok) {
      const detail = body?.detail;
      if (typeof detail === "string") throw new Error(detail);
      if (Array.isArray(detail)) {
        const msg = detail.map((d) => `${(d.loc || []).slice(1).join(".")}：${d.msg}`).join("；");
        throw new Error(`参数校验失败：${msg || "请求字段缺失"}`);
      }
      throw new Error(`请求失败：HTTP ${res.status}`);
    }
    return body;
  }

  function setBusy(busy) {
    for (const id of ["generate-btn", "demo-btn", "evaluate-btn"]) $(id).disabled = busy;
    $("health").innerHTML = busy
      ? '<span class="loading">COMPUTING</span>'
      : '<span class="status-dot" id="health-dot"></span>引擎就绪';
  }

  function renderIngredientChips() {
    const box = $("ingredient-chips");
    const q = (state.ingQuery || "").trim().toLowerCase();
    const entries = Object.entries(state.ingredients)
      .filter(([key, spec]) => !q || spec.name_zh.toLowerCase().includes(q) || key.toLowerCase().includes(q) || (spec.note || "").toLowerCase().includes(q))
      .sort(([ka], [kb]) => Number(state.selected.has(kb)) - Number(state.selected.has(ka)) || ka.localeCompare(kb));
    box.innerHTML = entries
      .map(([key, spec]) => `
        <button class="chip" type="button" data-key="${h(key)}" aria-pressed="${state.selected.has(key)}"
          title="${h(spec.note || "")}">${h(spec.name_zh)}</button>`)
      .join("");
    $("ing-count").textContent = `${state.selected.size} / ${Object.keys(state.ingredients).length}`;
    box.querySelectorAll(".chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.key;
        if (state.selected.has(key)) state.selected.delete(key);
        else state.selected.add(key);
        btn.setAttribute("aria-pressed", String(state.selected.has(key)));
        $("ing-count").textContent = `${state.selected.size} / ${Object.keys(state.ingredients).length}`;
      });
    });
  }

  function renderTemplates() {
    const sel = $("template-select");
    sel.innerHTML = Object.entries(state.templates)
      .map(([key, t]) => `<option value="${h(key)}">${h(t.name_zh)} · ${h(key)}</option>`)
      .join("");
    sel.value = state.template;
    sel.addEventListener("change", () => { state.template = sel.value; renderReferences(); });
  }

  function renderCatalog() {
    const groups = { P: "P · 预处理", C: "C · 热加工", S: "S · 调味", M: "M · 修饰" };
    $("operator-catalog").innerHTML = Object.entries(groups).map(([phase, title]) => {
      const ops = state.operators.filter((op) => op.phase === phase);
      return `<div class="op-group">
        <p class="op-group__head">${h(title)}</p>
        <div class="op-list">${ops.map((op) =>
          `<button class="chip mono" type="button" data-symbol="${h(op.symbol)}" title="${h(op.description)}">${h(op.symbol)}</button>`
        ).join("")}</div>
      </div>`;
    }).join("");
    $("operator-catalog").querySelectorAll(".chip").forEach((btn) => {
      btn.addEventListener("click", () => appendOperator(btn.dataset.symbol));
    });
  }

  function renderCandidates(candidates, selectedIndex = 0) {
    const list = $("candidate-list");
    $("cand-count").textContent = `${candidates.length} CANDIDATES`;
    if (!candidates.length) {
      list.innerHTML = '<p class="empty">没有通过硬约束的候选，请调整食材组合或味型。</p>';
      return;
    }
    list.innerHTML = candidates.map((c, idx) => `
      <button class="cand" type="button" role="option" aria-selected="${idx === selectedIndex}"
        aria-pressed="${idx === selectedIndex}" data-index="${idx}">
        <span class="cand__rank">${String(idx + 1).padStart(2, "0")}</span>
        <span>
          <span class="cand__name">${h(c.name)}</span>
          <span class="cand__meta" title="${h((c.calls || []).map((x) => x.symbol).join(" → "))}">${h(c.mode)} · ${h((c.calls || []).map((x) => x.symbol).join(" → "))}</span>
        </span>
        <span class="cand__score">${fmt(c.score.total)}</span>
      </button>`).join("");
    list.querySelectorAll(".cand").forEach((btn) => {
      btn.addEventListener("click", () => loadCandidate(candidates[Number(btn.dataset.index)], Number(btn.dataset.index)));
    });
  }

  function renderRail(calls) {
    const rail = $("operator-rail");
    if (!calls.length) {
      rail.innerHTML = '<p class="empty">算子链为空，可从下方目录追加算子。</p>';
      return;
    }
    rail.innerHTML = calls.map((c, idx) => `
      <button class="rail__node" type="button" data-step="${idx}" data-phase="${h(c.phase || phaseOf(c.symbol))}"
        aria-pressed="${idx === state.selectedStep}">
        <span class="rail__idx">STEP ${String(idx + 1).padStart(2, "0")} / ${h(c.phase || phaseOf(c.symbol))}</span>
        <span class="rail__sym">${h(c.symbol)}</span>
        <span class="rail__meta">${h((c.ingredients || []).join(", ") || "全锅")} · ${h(summarizeParams(c.params))}</span>
      </button>`).join("");
    rail.querySelectorAll(".rail__node").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedStep = Number(btn.dataset.step);
        rail.querySelectorAll(".rail__node").forEach((n) =>
          n.setAttribute("aria-pressed", String(n === btn)));
        renderStepDetail();
      });
    });
  }

  function phaseOf(symbol) {
    return state.operators.find((op) => op.symbol === symbol)?.phase || "?";
  }

  function summarizeParams(params) {
    if (!params) return "";
    const entries = Object.entries(params).slice(0, 2);
    return entries.map(([k, v]) => `${k}=${Array.isArray(v) ? v.join("/") : v}`).join(" ");
  }

  function renderStepDetail() {
    const box = $("step-detail");
    const ev = state.evaluation;
    const idx = state.selectedStep;
    if (!ev || idx < 0 || !ev.traces[idx]) {
      box.innerHTML = '<p class="step-placeholder">点击上方任一算子节点，查看该步对熟度、水分、美拉德与光泽的增量影响。</p>';
      return;
    }
    const t = ev.traces[idx];
    const rows = Object.entries(t.delta || {}).map(([key, d]) => {
      const cells = ["done", "water", "maillard", "gloss"]
        .map((field) => `<td class="${d[field] > 0 ? "pos" : d[field] < 0 ? "neg" : ""}">${signed(d[field], 2)}</td>`)
        .join("");
      return `<tr><td>${h(key)}</td>${cells}<td>${h(state.ingredients[key]?.name_zh || key)}</td></tr>`;
    }).join("");
    box.innerHTML = `
      <p class="field__label" style="margin-top: var(--space-3);">STEP ${String(t.step).padStart(2, "0")} · ${h(t.symbol)} — ${h(t.summary)}
        ${t.skipped ? '<span class="tag tag--err">已跳过</span>' : '<span class="tag tag--ok">已执行</span>'}</p>
      <div style="overflow-x:auto;"><table class="data-table">
        <thead><tr><th>食材</th><th>Δ熟度</th><th>Δ水分</th><th>Δ美拉德</th><th>Δ光泽</th><th>名称</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="6" class="muted">该步无食材状态差分（体系级调味）</td></tr>'}</tbody>
      </table></div>
      ${t.notes?.length ? `<p class="panel__hint" style="margin-top: var(--space-2);">${h(t.notes.join(" · "))}</p>` : ""}`;
  }

  function renderScores(report, explanation) {
    const channels = report.channels || {};
    for (const key of ["color", "aroma", "taste"]) {
      $(`score-${key}`).textContent = fmt(channels[key]);
      $(`fill-${key}`).style.width = `${Math.min(100, Math.max(0, channels[key] || 0))}%`;
    }
    $("score-novelty").textContent = fmt(report.novelty * 100);
    $("fill-novelty").style.width = `${Math.min(100, Math.max(0, report.novelty * 100))}%`;
    $("readout-total").textContent = fmt(report.total);
    $("readout-name").textContent = report.name;
    $("readout-novelty").textContent = `NOVELTY ${fmt(report.novelty, 2)}`;
    const pct = Math.min(100, Math.max(0, Number(report.total) || 0));
    $("readout-ring").style.setProperty("--score-pct", String(pct));
    $("readout-grade").textContent = pct >= 92 ? "灶火纯青" : pct >= 85 ? "火候到位" : pct >= 75 ? "初具风味" : "仍需调校";

    const attr = report.attribution || [];
    $("attribution-table").querySelector("tbody").innerHTML = attr.length
      ? attr.map((a) => {
          const cell = (v) => `<td class="${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${signed(v, 1)}</td>`;
          return `<tr><td>${h(a.symbol)}</td>${cell(a.color)}${cell(a.aroma)}${cell(a.taste)}<td>${a.count}</td></tr>`;
        }).join("")
      : '<tr><td colspan="5" class="muted">暂无归因数据</td></tr>';

    const diag = report.diagnosis || [];
    $("diagnosis-list").innerHTML = diag.length
      ? diag.map((d) => `<li>${h(d)}</li>`).join("")
      : '<li>三通道协调，无显著短板。</li>';
    $("explanation").textContent = explanation || "";

    const violations = report.violations || [];
    $("constraint-status").innerHTML = violations.length
      ? `<span class="tag tag--err">${violations.length} 项违规</span> ${h(violations.join("；"))}`
      : '<span class="tag tag--ok">可行</span> 热力学 / 水分 / 时序偏序均通过';
    renderNutrition(report.nutrition);
    renderReferences();
  }

  function renderNutrition(nut) {
    const box = $("nutrition-box");
    if (!nut) { box.hidden = true; return; }
    box.hidden = false;
    $("nut-sodium").textContent = `${fmt(nut.sodium_mg, 0)} mg`;
    $("nut-fat").textContent = `${fmt(nut.fat_g, 1)} g`;
    $("nut-kcal").textContent = `${fmt(nut.calories_kcal, 0)} kcal`;
    $("nut-protein").textContent = `${fmt(nut.protein_g, 1)} g`;
    $("nut-sodium-limit").textContent = `上限 ${fmt(nut.limits.sodium_limit_mg, 0)}`;
    $("nut-fat-limit").textContent = `上限 ${fmt(nut.limits.fat_limit_g, 0)}`;
    $("nut-kcal-limit").textContent = `上限 ${fmt(nut.limits.calorie_limit_kcal, 0)}`;
    $("nutrition-status").innerHTML = nut.compliant
      ? '<span class="tag tag--ok">合规</span>'
      : `<span class="tag tag--err">${nut.violations.length} 项超限</span>`;
    $("nutrition-violations").textContent = nut.compliant
      ? "估算基于食材文献库与算子用油/调料参数，非实验室实测；可在左侧调整个体化上限。"
      : nut.violations.join("；");
  }

  function renderReferences() {
    const std = state.standards[state.template];
    const cal = state.calibration;
    const assay = state.assays;
    const cards = [];
    if (std) {
      cards.push(["味型标准 · " + std.name_zh, `${std.standard_status} · 单份钠目标 ${std.sodium_mg_per_serving}mg · 容差 ${std.tolerance}`]);
      cards.push(["标准 Sauce 配比", Object.entries(std.sauce_ratio).map(([k, v]) => `${k}=${v}`).join(" / ")]);
      cards.push(["糖酸比 / 基准份量", `${std.sugar_acid_ratio.join(":")} · ${state.standardsBaseG || 200}g 主料`]);
    }
    if (assay) {
      const v = assay.summary.validation;
      cards.push(["食材实测/文献库", `${assay.summary.count} 种 · 覆盖 ${Math.round(v.coverage * 100)}% · 区间内 ${v.within_range}/${v.ingredients}`]);
      cards.push(["来源类型分布", Object.entries(assay.summary.by_source_type).map(([k, v2]) => `${k}:${v2}`).join(" / ")]);
    }
    if (cal) {
      const active = cal.profiles[cal.active];
      cards.push(["活动标定 profile", `${cal.active} · ${active ? active.source_type : ""}`]);
      cards.push(["标定溯源", active ? active.reference : "--"]);
    }
    $("ref-grid").innerHTML = cards.map(([k, v]) =>
      `<div class="kv"><div class="kv__k">${h(k)}</div><div class="kv__v">${h(v)}</div></div>`
    ).join("");
    $("ref-note").textContent = "文献区间与机理先验已显式标注来源类型，导入真实检测数据后可替换内存覆盖层与拟合标定 profile。";
  }

  function renderCalibration() {
    const cal = state.calibration;
    if (!cal) return;
    $("calibration-select").innerHTML = Object.keys(cal.profiles)
      .map((k) => `<option value="${h(k)}">${h(k)} · ${h(cal.profiles[k].name_zh)}</option>`)
      .join("");
    $("calibration-select").value = cal.active;
    const active = cal.profiles[cal.active];
    $("calibration-source").textContent = active
      ? `${active.source_type} · ${active.reference}`
      : "";
  }

  function renderWorkflow(wf) {
    state.workflowText = wf.text || "";
    $("wf-time").textContent = `预计约 ${wf.estimated_times.total_text} · 热加工 ${wf.estimated_times.cook_text}`;
    $("wf-overview").textContent = wf.overview;
    $("wf-ingredients").innerHTML = (wf.ingredients_list || []).map((i) =>
      `<span class="wf-ing">${h(i.name_zh)}<em>${h(i.serving_g)}g · ${h(i.role)}</em></span>`
    ).join("");
    $("wf-seasonings").textContent = wf.seasonings?.length
      ? `调味料参考：${wf.seasonings.join("、")}`
      : "";
    const groups = [];
    for (const st of wf.steps || []) {
      const last = groups[groups.length - 1];
      if (!last || last.stage !== st.stage) groups.push({ stage: st.stage, items: [st] });
      else last.items.push(st);
    }
    let html = "";
    groups.forEach((g, gi) => {
      const stageTitle = g.stage.split("·")[1]?.trim() || g.stage;
      const cards = g.items.map((st) => `<article class="wf-step">
        <div class="wf-step__head"><span><b class="wf-step__no">${String(st.index).padStart(2, "0")}</b>${h(st.symbol)}</span><span class="wf-step__tag">${h(st.stage.split("·")[0].trim())}</span></div>
        <p class="wf-step__text">${h(st.text)}</p>
        <p class="wf-step__hint"><span>要点</span>${h(st.hint)}</p>
      </article>`).join("");
      html += `<section class="wf-group">
        <div class="wf-group__aside"><span class="wf-group__idx">PHASE ${String(gi + 1).padStart(2, "0")}</span><h3 class="wf-stage">${h(stageTitle)}</h3></div>
        <div class="wf-group__steps">${cards}</div>
      </section>`;
    });
    $("wf-steps").innerHTML = html || '<p class="empty">当前算子链为空，无法生成流程。</p>';
    $("wf-tips").innerHTML = (wf.tips || []).map((t) => `<li>${h(t)}</li>`).join("");
  }

  async function loadWorkflow() {
    if (!state.calls.length || !state.ingredientsOfDish?.length) return;
    try {
      const wf = await api("/api/project", {
        method: "POST",
        body: JSON.stringify({
          name: state.currentName || "这道菜",
          ingredients: state.ingredientsOfDish,
          calls: state.calls,
          template: state.template,
        }),
      });
      renderWorkflow(wf);
    } catch (err) {
      $("wf-overview").textContent = `流程投影失败：${err.message}`;
    }
  }

  function randomizeIngredients() {
    const specs = state.ingredients;
    const vegKeys = Object.keys(specs).filter((k) => ["蔬菜", "根茎", "菌菇"].includes(specs[k].category));
    const anchorPool = Object.keys(specs).filter((k) => ["肉类", "水产", "蛋类", "豆制品"].includes(specs[k].category));
    const pickOne = (arr) => arr[Math.floor(Math.random() * arr.length)];
    const picked = new Set([pickOne(anchorPool)]);
    const nVeg = 1 + Math.floor(Math.random() * 2);
    while ([...picked].filter((k) => vegKeys.includes(k)).length < nVeg) {
      picked.add(pickOne(vegKeys));
    }
    state.selected = picked;
    state.ingQuery = "";
    $("ing-search").value = "";
    renderIngredientChips();
    generate();
  }

  async function evaluateCurrent() {
    if (!state.calls.length) return;
    setBusy(true);
    try {
      const data = await api("/api/evaluate", {
        method: "POST",
        body: JSON.stringify({
          name: state.currentName || "当前算子链",
          ingredients: state.ingredientsOfDish,
          calls: state.calls,
          template: state.template,
          novelty_lambda: Number($("lambda-range").value),
          check_feasibility: true,
          profile: buildProfile(),
          use_assays: useAssays(),
        }),
      });
      state.evaluation = data;
      foodLab.mount($("plate-view"),{name:state.currentName,traces:data.traces,specs:state.ingredients,assays:state.assays?.items});
      renderScores(data.report, data.explanation);
      renderStepDetail();
      await loadWorkflow();
      // 同步当前候选卡分数，避免与重评后的总分不一致
      const idx = state.activeCandidateIndex;
      if (idx !== null && idx !== undefined) {
        const card = document.querySelector(`.cand[data-index="${idx}"] .cand__score`);
        if (card) card.textContent = fmt(data.report.total);
      }
    } catch (err) {
      toast(err.message);
    } finally {
      setBusy(false);
    }
  }

  function loadCandidate(cand, index = 0) {
    state.activeCandidateIndex = index;
    state.currentName = cand.name;
    state.calls = cand.calls || [];
    state.ingredientsOfDish = cand.ingredients || state.ingredientsOfDish || [...state.selected];
    state.template = cand.template || state.template;
    state.selectedStep = -1;
    $("template-select").value = state.template;
    renderRail(state.calls);
    document.querySelectorAll(".cand").forEach((n) => {
      const active = Number(n.dataset.index) === index;
      n.setAttribute("aria-pressed", String(active));
      n.setAttribute("aria-selected", String(active));
    });
    evaluateCurrent();
  }

  async function generate() {
    if (!state.selected.size) { toast("请至少选择一个核心食材。"); return; }
    setBusy(true);
    try {
      const data = await api("/api/generate", {
        method: "POST",
        body: JSON.stringify({
          core_ingredients: [...state.selected],
          template: state.template,
          mode: $("mode-select").value,
          count: 6,
          novelty_lambda: Number($("lambda-range").value),
          profile: buildProfile(),
          use_assays: useAssays(),
        }),
      });
      renderCandidates(data.candidates);
      if (data.candidates.length) loadCandidate(data.candidates[0]);
    } catch (err) {
      toast(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function loadDemo() {
    setBusy(true);
    try {
      const data = await api("/api/demo");
      const before = data.initial.report;
      const after = data.repaired.report;
      state.currentName = data.name;
      state.calls = data.repaired.calls;
      state.ingredientsOfDish = data.ingredients;
      state.template = data.template;
      state.selectedStep = -1;
      $("template-select").value = data.template;
      $("mode-select").value = "auto";
      renderCandidates([{
        name: `${data.name} · 初稿`,
        mode: "demo-before",
        calls: data.initial.calls,
        ingredients: data.ingredients,
        template: data.template,
        score: before,
      }, {
        name: data.name,
        mode: "demo-repaired",
        calls: data.repaired.calls,
        ingredients: data.ingredients,
        template: data.template,
        score: after,
      }], 1);
      renderRail(state.calls);
      state.evaluation = { traces: data.repaired.traces };
      renderScores(after, `${data.initial.explanation} → 修复后：${data.repaired.explanation}`);
      state.activeCandidateIndex = 1;
      await evaluateCurrent();
      const currentTotal = state.evaluation?.report?.total ?? after.total;
      $("cand-count").textContent = `DEMO · ${fmt(before.total)} → ${fmt(currentTotal)}`;
    } catch (err) {
      toast(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function appendOperator(symbol) {
    if (!state.calls.length) {
      toast("请先生成候选或加载示例，再追加算子。");
      return;
    }
    const op = state.operators.find((o) => o.symbol === symbol);
    if (!op) return;
    const baseTargets = (state.ingredientsOfDish && state.ingredientsOfDish.length)
      ? state.ingredientsOfDish
      : [...state.selected];
    let targets = op.phase === "P" || op.phase === "C" ? [...baseTargets] : [];
    // 按适用类别过滤目标食材，避免追加后触发不适用违规
    const allowedCat = { protein: ["肉类", "水产", "蛋类"], vegetable: ["蔬菜", "根茎", "菌菇"], tofu: ["豆制品"] };
    if (targets.length && allowedCat[op.applicable]) {
      targets = targets.filter((k) => allowedCat[op.applicable].includes(state.ingredients[k]?.category));
    }
    const params = { ...(op.default_params || {}) };
    for (const key of op.required_params || []) {
      if (params[key] === undefined) {
        if (key === "kinds") params[key] = ["garlic"];
        else if (key === "kind" && symbol === "Sauce") {
          params[key] = state.templates[state.template]?.sauce_hint?.kind || "light";
        } else if (key === "kind") params[key] = "scallion";
      }
    }
    if (symbol === "StirFry_dry" && !params.temp_c) params.temp_c = 175.0;
    state.calls.push({ symbol, ingredients: targets, params, phase: op.phase });
    renderRail(state.calls);
    await evaluateCurrent();
  }

  function setupReveal() {
    if (!("IntersectionObserver" in window)) {
      document.querySelectorAll(".reveal").forEach((el) => el.classList.add("in"));
      return;
    }
    const io = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) { entry.target.classList.add("in"); io.unobserve(entry.target); }
      });
    }, { threshold: 0.08 });
    document.querySelectorAll(".reveal").forEach((el) => io.observe(el));
  }

  function setupProfileControls() {
    $("ing-search").addEventListener("input", () => {
      state.ingQuery = $("ing-search").value;
      renderIngredientChips();
    });
    $("random-ing-btn").addEventListener("click", randomizeIngredients);
    $("wf-copy").addEventListener("click", async () => {
      if (!state.workflowText) { toast("请先生成或载入一道菜的流程再复制。"); return; }
      try {
        await navigator.clipboard.writeText(state.workflowText);
        toast("完整制作流程已复制到剪贴板。");
      } catch (_) {
        toast("当前环境限制自动复制，可直接选中本面板文字复制。");
      }
    });
    $("diet-select").addEventListener("change", () => {
      const preset = state.profileDefaults?.diets[$("diet-select").value];
      if (preset) {
        $("sodium-limit").placeholder = String(preset.sodium_limit_mg);
        $("fat-limit").placeholder = String(preset.fat_limit_g);
      }
      if (state.calls.length) evaluateCurrent();
    });
    for (const id of ["emphasize-select", "sodium-limit", "fat-limit", "strict-nutrition", "use-assays"]) {
      $(id).addEventListener("change", () => { if (state.calls.length) evaluateCurrent(); });
    }
    $("calibration-select").addEventListener("change", async () => {
      try {
        const res = await api("/api/calibration/select", {
          method: "POST",
          body: JSON.stringify({ profile: $("calibration-select").value }),
        });
        state.calibration.active = res.active;
        renderCalibration();
        renderReferences();
        if (state.calls.length) await evaluateCurrent();
      } catch (err) { toast(err.message); }
    });
  }

  async function init() {
    setupReveal();
    $("lambda-range").addEventListener("input", () => { $("lambda-val").textContent = $("lambda-range").value; });
    $("generate-btn").addEventListener("click", generate);
    $("demo-btn").addEventListener("click", loadDemo);
    $("evaluate-btn").addEventListener("click", evaluateCurrent);
    setupProfileControls();
    try {
      const [health, ingredients, templates, operators, standards, calibration, assays, profileDefaults] = await Promise.all([
        api("/api/health"), api("/api/ingredients"), api("/api/templates"), api("/api/operators"),
        api("/api/standards"), api("/api/calibration"), api("/api/assays"), api("/api/profile/defaults"),
      ]);
      state.ingredients = ingredients;
      state.templates = templates;
      state.operators = operators;
      state.standards = standards.items;
      state.standardsBaseG = standards.base_serving_g;
      state.calibration = calibration;
      state.assays = assays;
      state.profileDefaults = profileDefaults;
      $("stat-ing-count").textContent = String(Object.keys(ingredients).length);
      renderIngredientChips();
      renderTemplates();
      renderCatalog();
      renderCalibration();
      renderReferences();
      $("health").innerHTML = `<span class="status-dot"></span>引擎就绪 · ${health.version} · ${health.operators} 算子`;
      await loadDemo();
    } catch (err) {
      $("health").innerHTML = '<span class="status-dot" data-state="error"></span>引擎未连接';
      toast(`初始化失败：${err.message}`);
    }
  }

  init();
})();
