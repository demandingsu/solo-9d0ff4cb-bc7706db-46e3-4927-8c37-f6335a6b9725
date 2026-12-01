"use strict";

const $ = (id) => document.getElementById(id);
let STATE = null;          // 最近一次服务端工作底谱快照
let LISTING = null;        // 最近一次「列出方案」快照 {id, plans, ranges}
let SELECTED_PLAN_ID = null;

const DEMO = {
  lyrics: "茉莉花开时",
  voiceA: "C4:2 D4:2 E4:2 C4:2 G4:2 A4:2 E4:2 G4:2",
  voiceB: "C3:2 C3:2 E3:2 G3:2 C3:4 G3:4",
  rangeALow: "G3",
  rangeAHigh: "C6",
  rangeBLow: "C2",
  rangeBHigh: "G4",
};

async function api(path, body) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.ok) throw new Error(data.error || `请求失败 (${res.status})`);
  return data;
}

async function apiGet(path) {
  const res = await fetch(path);
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.ok) throw new Error(data.error || `请求失败 (${res.status})`);
  return data;
}

function toast(msg, isErr) {
  const t = $("toast");
  t.textContent = msg;
  t.className = isErr ? "err" : "ok";
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.add("hidden"), 7000);
  t.classList.remove("hidden");
}

function absUrl(path) {
  return `${window.location.origin}${path}`;
}

async function copyText(text, btn) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (e) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
  if (btn) {
    const old = btn.textContent;
    btn.textContent = "已复制 ✓";
    setTimeout(() => { btn.textContent = old; }, 1600);
  }
  toast("链接已复制");
}

// ---------------------------------------------------------------- 底谱渲染

function render(state) {
  STATE = state;
  const has = !!state;
  $("score").classList.toggle("hidden", !has);
  $("edit").classList.toggle("hidden", !has);
  $("arrange").classList.toggle("hidden", !has);
  if (!has) { $("grid").innerHTML = ""; return; }

  $("meta").textContent =
    `共 ${state.totalGrids} 格（${state.totalGrids / 2} 拍），` +
    `${state.lyrics.length} 字，${state.sharedOnsets.length} 个共有起拍`;

  const grid = $("grid");
  grid.innerHTML = "";
  const T = state.totalGrids;

  const mkRow = (label) => {
    const row = document.createElement("div");
    row.className = "grow";
    const lab = document.createElement("div");
    lab.className = "glabel";
    lab.textContent = label;
    row.appendChild(lab);
    const cells = document.createElement("div");
    cells.className = "gcells";
    cells.style.gridTemplateColumns = `repeat(${T}, minmax(18px,1fr))`;
    row.appendChild(cells);
    grid.appendChild(row);
    return cells;
  };

  // 声部行：音符块按 colspan 铺开
  for (const [key, name] of [["A", "高声部 A"], ["B", "低声部 B"]]) {
    const cells = mkRow(name);
    state.voices[key].notes.forEach((n, i) => {
      const b = document.createElement("div");
      b.className = `note c${n.midi % 12}`;
      b.style.gridColumn = `span ${n.dur}`;
      b.textContent = `#${i} ${n.pitch}×${n.dur}`;
      b.title = `音符 #${i}：${n.pitch}，${n.dur} 格`;
      cells.appendChild(b);
    });
  }

  // 共有起拍刻度行
  const marks = mkRow("共有起拍");
  for (let g = 0; g < T; g++) {
    const c = document.createElement("div");
    c.className = "tick" + (state.sharedOnsets.includes(g) ? " shared" : "");
    c.textContent = g;
    marks.appendChild(c);
  }

  // 对位行：字落在起拍格
  const align = mkRow("唱词对位");
  const posOf = new Map();
  state.alignment.forEach((p, i) => posOf.set(p, i));
  for (let g = 0; g < T; g++) {
    const c = document.createElement("div");
    c.className = "slot";
    if (posOf.has(g)) {
      const i = posOf.get(g);
      c.classList.add("word");
      if (state.locked[i]) c.classList.add("locked");
      c.textContent = state.lyrics[i] + (state.locked[i] ? "🔒" : "");
      c.title = `第 ${i + 1} 字，第 ${g} 格起拍` + (state.locked[i] ? "（已锁定）" : "（点击锁定）");
      c.onclick = async () => {
        try {
          const r = await api("/api/lock", { index: i, locked: !STATE.locked[i] });
          render(r.state);
        } catch (e) { toast(e.message, true); }
      };
    }
    align.appendChild(c);
  }
}

async function refresh() {
  const r = await fetch("/api/state").then((x) => x.json());
  render(r.empty ? null : r.state);
}

// ---------------------------------------------------------------- 录入 / 改谱

$("btnDemo").onclick = () => {
  $("lyrics").value = DEMO.lyrics;
  $("voiceA").value = DEMO.voiceA;
  $("voiceB").value = DEMO.voiceB;
  $("rangeALow").value = DEMO.rangeALow;
  $("rangeAHigh").value = DEMO.rangeAHigh;
  $("rangeBLow").value = DEMO.rangeBLow;
  $("rangeBHigh").value = DEMO.rangeBHigh;
};

$("btnCreate").onclick = async () => {
  try {
    const r = await api("/api/song", {
      lyrics: $("lyrics").value,
      voiceA: $("voiceA").value,
      voiceB: $("voiceB").value,
    });
    render(r.state);
    $("result").innerHTML = "";
    toast("已录入并完成首次对位，可继续第 4 步选调发谱");
  } catch (e) { toast(e.message, true); }
};

$("btnReset").onclick = async () => {
  await api("/api/reset");
  render(null);
  LISTING = null;
  SELECTED_PLAN_ID = null;
  $("plansList").classList.add("hidden");
  $("plansList").innerHTML = "";
  $("publishBox").classList.add("hidden");
  $("publishResult").innerHTML = "";
  $("plansMsg").innerHTML = "";
  toast("工作台已清空；已发出的旧链接仍可打开");
};

$("editOp").onchange = () =>
  $("offsetWrap").classList.toggle("hidden", $("editOp").value !== "split");

$("btnEdit").onclick = async () => {
  const body = {
    voice: $("editVoice").value,
    op: $("editOp").value,
    index: parseInt($("editIndex").value, 10),
  };
  if (body.op === "split") body.offset = parseInt($("editOffset").value, 10);
  try {
    const r = await api("/api/edit", body);
    render(r.state);
    const moved = STATE.alignment.map((p, i) => [STATE.lyrics[i], p]);
    $("result").innerHTML =
      `<p class="ok">改谱成功，已重新对位；各字相对改谱前共挪动 <b>${r.moved}</b> 格（锁定字未动）。</p>` +
      "<p>当前对位：" +
      moved.map(([ch, p], i) => `${i + 1}.${ch}→第${p}格`).join("，") + "</p>" +
      '<p class="hint">提示：底谱已变，之前列出的选调方案发谱时会被拦下并要求重新选调。</p>';
  } catch (e) {
    $("result").innerHTML = `<p class="err">${e.message}</p>`;
    toast(e.message, true);
  }
};

// ---------------------------------------------------------------- 选调方案

function readRangeInputs() {
  return {
    A: { low: $("rangeALow").value.trim(), high: $("rangeAHigh").value.trim() },
    B: { low: $("rangeBLow").value.trim(), high: $("rangeBHigh").value.trim() },
  };
}

function fillRangesFromScore() {
  if (!STATE) { toast("请先录入底谱", true); return; }
  const span = (key) => {
    const ms = STATE.voices[key].notes.map((n) => n.midi);
    return [Math.min(...ms), Math.max(...ms)];
  };
  const name = (m) => {
    const names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
    return `${names[m % 12]}${Math.floor(m / 12) - 1}`;
  };
  const [aLo, aHi] = span("A");
  const [bLo, bHi] = span("B");
  $("rangeALow").value = name(aLo);
  $("rangeAHigh").value = name(aHi);
  $("rangeBLow").value = name(bLo);
  $("rangeBHigh").value = name(bHi);
  toast("已按当前底谱实际音域填充（恰好容纳原谱；放宽上限可获得更多移调方案）");
}

$("btnRangeDemo").onclick = () => {
  $("rangeALow").value = DEMO.rangeALow;
  $("rangeAHigh").value = DEMO.rangeAHigh;
  $("rangeBLow").value = DEMO.rangeBLow;
  $("rangeBHigh").value = DEMO.rangeBHigh;
};

$("btnRangeFromScore").onclick = fillRangesFromScore;

function planChip(text, cls) {
  return `<span class="chip ${cls || ""}">${text}</span>`;
}

function renderPlans(listing) {
  LISTING = listing;
  SELECTED_PLAN_ID = listing.plans.length ? listing.plans[0].id : null;
  const box = $("plansList");
  box.classList.remove("hidden");
  if (!listing.plans.length) {
    box.innerHTML = '<p class="err">没有方案同时满足音域与逐格高低关系，请放宽某部音域后重新列出。</p>';
    $("publishBox").classList.add("hidden");
    return;
  }
  box.innerHTML =
    `<p class="hint">在 ${listing.totalCombos} 种参数组合（共同 −6..+6 半音 × 各部 3 种八度）中，` +
    `<b class="ok">${listing.plans.length} 个方案</b> 满足全部硬约束（已按改动从小到大排序，有效移位相同的组合已合并）。点选一个方案：</p>` +
    '<div class="plan-table"></div>';
  const table = box.querySelector(".plan-table");
  listing.plans.forEach((p, idx) => {
    const row = document.createElement("label");
    row.className = "plan-row" + (p.id === SELECTED_PLAN_ID ? " selected" : "");
    row.innerHTML =
      `<input type="radio" name="plan" value="${p.id}" ${p.id === SELECTED_PLAN_ID ? "checked" : ""}>` +
      `<div class="plan-body">` +
      `<div class="plan-head"><b>方案 ${idx + 1}</b><span class="plan-label">${p.label}</span></div>` +
      `<div class="plan-chips">` +
      planChip(`共同移调 ${p.commonShift > 0 ? "+" : ""}${p.commonShift} 半音`, "c-common") +
      planChip(`A 八度 ${p.octA > 0 ? "升一个" : p.octA < 0 ? "降一个" : "不翻"}（有效 ${p.shiftA > 0 ? "+" : ""}${p.shiftA}）`, "c-a") +
      planChip(`B 八度 ${p.octB > 0 ? "升一个" : p.octB < 0 ? "降一个" : "不翻"}（有效 ${p.shiftB > 0 ? "+" : ""}${p.shiftB}）`, "c-b") +
      planChip(`A 移后 ${p.resultRangeA.lowName}–${p.resultRangeA.highName} ✓`, "c-fit") +
      planChip(`B 移后 ${p.resultRangeB.lowName}–${p.resultRangeB.highName} ✓`, "c-fit") +
      `</div></div>`;
    row.querySelector("input").addEventListener("change", () => {
      SELECTED_PLAN_ID = p.id;
      box.querySelectorAll(".plan-row").forEach((r) => r.classList.remove("selected"));
      row.classList.add("selected");
      updateSelectedLabel();
    });
    table.appendChild(row);
  });
  updateSelectedLabel();
  $("publishBox").classList.remove("hidden");
}

function updateSelectedLabel() {
  const p = LISTING.plans.find((x) => x.id === SELECTED_PLAN_ID);
  $("selectedPlanLabel").textContent = p ? `方案 #${LISTING.plans.indexOf(p) + 1}：${p.label}` : "";
}

$("btnPlans").onclick = async () => {
  const ranges = readRangeInputs();
  if (!ranges.A.low || !ranges.A.high || !ranges.B.low || !ranges.B.high) {
    toast("请先填写两部各自的最低音和最高音", true);
    return;
  }
  $("plansMsg").innerHTML = '<p class="hint">正在枚举方案…</p>';
  $("publishResult").innerHTML = "";
  try {
    const r = await api("/api/plans", { ranges });
    $("plansMsg").innerHTML = "";
    renderPlans(r.listing);
    toast(`已列出 ${r.listing.plans.length} 个可行方案`);
    $("plansList").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (e) {
    $("plansMsg").innerHTML = `<p class="err">${e.message}</p>`;
    toast(e.message, true);
  }
};

// ---------------------------------------------------------------- 发谱

function receiptHtml(pub, partKey) {
  const notesAbs = absUrl(pub.links.notes);
  const lyricsAbs = absUrl(pub.links.lyrics);
  return `
    <div class="receipt">
      <p class="ok">✅ 已为 <b>${pub.partLabel}</b> 发谱（记录号 ${pub.id.slice(0, 8)}，${pub.lyricsCount} 字）。
        请把下面两个只读链接分别发给该部团员 / 用于对照唱词落拍：</p>
      <div class="link-row">
        <div class="link-item">
          <span class="link-kind">① 该部音符分谱（只读）</span>
          <code class="link-url">${pub.links.notes}</code>
          <span class="link-actions">
            <a class="btn-mini" href="${pub.links.notes}" target="_blank" rel="noopener">打开</a>
            <button type="button" class="btn-mini secondary" data-copy="${notesAbs}">复制链接</button>
          </span>
        </div>
        <div class="link-item">
          <span class="link-kind">② 同一次发谱的唱词落拍（只读）</span>
          <code class="link-url">${pub.links.lyrics}</code>
          <span class="link-actions">
            <a class="btn-mini" href="${pub.links.lyrics}" target="_blank" rel="noopener">打开</a>
            <button type="button" class="btn-mini secondary" data-copy="${lyricsAbs}">复制链接</button>
          </span>
        </div>
      </div>
    </div>`;
}

async function doPublish(part) {
  if (!LISTING || SELECTED_PLAN_ID === null) {
    toast("请先列出方案并选择一个方案", true);
    return;
  }
  const ranges = readRangeInputs(); // 发谱时用表单当前值，服务端与列方案快照比对
  const box = $("publishResult");
  box.innerHTML = '<p class="hint">正在发谱…</p>';
  try {
    const r = await api("/api/publish", {
      listingId: LISTING.id,
      planId: SELECTED_PLAN_ID,
      part,
      ranges,
    });
    box.innerHTML = receiptHtml(r.publication, part);
    toast(`${r.publication.partLabel}发谱成功，已生成两个只读链接`);
    loadPublishes();
  } catch (e) {
    // 409：底谱或音域与列方案时不同 —— 明确提示重新选调，且服务端未发新谱
    box.innerHTML =
      `<p class="err">⛔ ${e.message}</p>` +
      '<p class="hint">请修改后重新点击「列出可选方案」，再选择方案发谱；本次没有生成任何新链接。</p>';
    toast(e.message, true);
    loadPublishes();
  }
}

$("btnPubA").onclick = () => doPublish("A");
$("btnPubB").onclick = () => doPublish("B");

// 复制按钮事件委托（发谱回执 + 历次列表）
document.addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-copy]");
  if (btn) {
    ev.preventDefault();
    copyText(btn.dataset.copy, btn);
  }
});

// ---------------------------------------------------------------- 历次发谱

async function loadPublishes() {
  const box = $("pubList");
  let r;
  try {
    r = await apiGet("/api/publishes");
  } catch (e) {
    box.innerHTML = `<p class="err">历次发谱加载失败：${e.message}</p>`;
    return;
  }
  if (!r.publishes.length) {
    box.innerHTML = '<p class="hint">还没有发谱记录。完成第 4 步后，这里会列出每次发谱的两个只读链接。</p>';
    return;
  }
  box.innerHTML = r.publishes.map((p) => {
    const time = p.createdAt.replace("T", " ").replace("+00:00", " UTC");
    return `
      <div class="pub-record">
        <div class="pub-record-head">
          <span class="pub-badge part-${p.part}">${p.partLabel}</span>
          <b>发谱 ${p.id.slice(0, 8)}</b>
          <span class="muted">${time} · ${p.lyricsCount} 字 / ${p.totalGrids} 格</span>
        </div>
        <div class="pub-record-plan">${p.plan.label}</div>
        <div class="link-row compact">
          <div class="link-item">
            <span class="link-kind">音符分谱</span>
            <code class="link-url">${p.links.notes}</code>
            <span class="link-actions">
              <a class="btn-mini" href="${p.links.notes}" target="_blank" rel="noopener">打开</a>
              <button type="button" class="btn-mini secondary" data-copy="${absUrl(p.links.notes)}">复制</button>
            </span>
          </div>
          <div class="link-item">
            <span class="link-kind">唱词落拍</span>
            <code class="link-url">${p.links.lyrics}</code>
            <span class="link-actions">
              <a class="btn-mini" href="${p.links.lyrics}" target="_blank" rel="noopener">打开</a>
              <button type="button" class="btn-mini secondary" data-copy="${absUrl(p.links.lyrics)}">复制</button>
            </span>
          </div>
        </div>
      </div>`;
  }).join("");
}

refresh();
loadPublishes();
