"use strict";

/* 只读领谱页：part.html（该部音符）与 lyrics.html（同一次发谱的唱词落拍）。
   数据全部来自 /api/publications/<pid> 的冻结快照，页面无任何写操作。 */

const body = document.body;
const PID = body.dataset.pid;
const PAGE = body.dataset.page;
const PART_OVERRIDE = body.dataset.part || null;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

function link(text, href, cls) {
  const a = el("a", cls || "share-link", text);
  a.href = href;
  a.target = "_blank";
  a.rel = "noopener";
  return a;
}

async function loadPublication() {
  const res = await fetch(`/api/publications/${encodeURIComponent(PID)}`);
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.ok) {
    const meta = document.getElementById("shareMeta");
    if (meta) meta.textContent = data.error || `链接加载失败（${res.status}）`;
    return null;
  }
  return data.publication;
}

function formatTime(iso) {
  return iso.replace("T", " ").replace("+00:00", " UTC");
}

function renderPart(pub) {
  const partKey = PART_OVERRIDE || pub.part;
  const part = pub.parts[partKey];
  const otherKey = partKey === "A" ? "B" : "A";
  const other = pub.parts[otherKey];
  document.title = `${part.label}分谱 · 发谱 ${pub.id.slice(0, 8)}`;
  document.getElementById("shareTitle").textContent =
    `${part.label} · 移调分谱（只读）`;
  document.getElementById("shareMeta").innerHTML =
    `发谱时间 ${formatTime(pub.createdAt)}　·　方案：${pub.plan.label}` +
    `　·　本部填写音域 ${pub.ranges[partKey].lowName}–${pub.ranges[partKey].highName}`;
  const lyricsLink = document.getElementById("lyricsLink");
  lyricsLink.href = `/p/${pub.id}/lyrics`;

  const grid = document.getElementById("partGrid");
  const T = part.totalGrids;

  const mkRow = (labelText) => {
    const row = el("div", "grow");
    row.appendChild(el("div", "glabel", labelText));
    const cells = el("div", "gcells");
    cells.style.gridTemplateColumns = `repeat(${T}, minmax(20px,1fr))`;
    row.appendChild(cells);
    grid.appendChild(row);
    return cells;
  };

  const cells = mkRow(part.label);
  part.notes.forEach((n, i) => {
    const b = el("div", `note c${n.midi % 12}`, `#${i} ${n.pitch}×${n.dur}`);
    b.style.gridColumn = `span ${n.dur}`;
    b.title = `音符 #${i}：${n.pitch}（MIDI ${n.midi}），${n.dur} 格`;
    cells.appendChild(b);
  });

  const ruler = mkRow("格号");
  for (let g = 0; g < T; g++) {
    ruler.appendChild(el("div", "tick" + (part.onsets.includes(g) ? " shared" : ""), String(g)));
  }

  // 对照刻度行：同一次选调中另一部的起拍位置（只显示刻度，不展示其音符）
  const otherRuler = mkRow(`${other.label}起拍`);
  for (let g = 0; g < T; g++) {
    otherRuler.appendChild(el("div", "tick" + (other.onsets.includes(g) ? " shared" : ""), ""));
  }

  document.getElementById("partFoot").textContent =
    `共 ${T} 格（${T / 2} 拍），${part.notes.length} 个音符。色块按音高区分；` +
    "黄底格号为本部音符起拍。本页为发谱时冻结的快照，助教后续改谱不影响本链接。";
}

function renderLyrics(pub) {
  document.title = `唱词落拍 · 发谱 ${pub.id.slice(0, 8)}`;
  const T = pub.parts.A.totalGrids;
  document.getElementById("shareMeta").innerHTML =
    `发谱时间 ${formatTime(pub.createdAt)}　·　同一次发谱方案：${pub.plan.label}` +
    `　·　共 ${pub.lyrics.length} 字 / ${T} 格（${T / 2} 拍）`;

  const nav = document.getElementById("partLinks");
  nav.appendChild(link("🎵 高声部 A 音符分谱", `/p/${pub.id}/A`));
  nav.appendChild(document.createTextNode("　"));
  nav.appendChild(link("🎵 低声部 B 音符分谱", `/p/${pub.id}/B`));

  const grid = document.getElementById("lyricsGrid");
  const mkRow = (labelText) => {
    const row = el("div", "grow");
    row.appendChild(el("div", "glabel", labelText));
    const cells = el("div", "gcells");
    cells.style.gridTemplateColumns = `repeat(${T}, minmax(20px,1fr))`;
    row.appendChild(cells);
    grid.appendChild(row);
    return cells;
  };

  const ruler = mkRow("格号");
  const onsetA = new Set(pub.parts.A.onsets);
  const onsetB = new Set(pub.parts.B.onsets);
  for (let g = 0; g < T; g++) {
    ruler.appendChild(el("div", "tick" + (onsetA.has(g) && onsetB.has(g) ? " shared" : ""), String(g)));
  }

  const align = mkRow("唱词落拍");
  const posOf = new Map(pub.alignment.map((p, i) => [p, i]));
  for (let g = 0; g < T; g++) {
    const c = el("div", "slot");
    if (posOf.has(g)) {
      const i = posOf.get(g);
      c.classList.add("word", "readonly-word");
      c.textContent = pub.lyrics[i];
      c.title = `第 ${i + 1} 字「${pub.lyrics[i]}」落在第 ${g} 格（第 ${g / 2} 拍）`;
    }
    align.appendChild(c);
  }

  const tbody = document.querySelector("#beatTable tbody");
  pub.lyrics.forEach((ch, i) => {
    const g = pub.alignment[i];
    const tr = document.createElement("tr");
    tr.appendChild(el("td", null, String(i + 1)));
    tr.appendChild(el("td", "lyric-cell", ch));
    tr.appendChild(el("td", null, `第 ${g} 格`));
    tr.appendChild(el("td", null, `第 ${g / 2} 拍`));
    tbody.appendChild(tr);
  });
}

loadPublication().then((pub) => {
  if (!pub) return;
  if (PAGE === "part") renderPart(pub);
  else if (PAGE === "lyrics") renderLyrics(pub);
});
