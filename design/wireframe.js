"use strict";
/* Vide/Plein wireframe, round 3. Every number comes from data.js (design/extract_data.py).
   Items marked FIXTURE are wireframe stand-ins and say so on screen. */
const VP = window.VP, ARR = window.PARIS_ARR || [];
const RP = VP.replay, AG = VP.agent, EV = VP.evaluation, LV = VP.live;
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const icon = (id, size = 16) => `<svg width="${size}" height="${size}" aria-hidden="true"><use href="#i-${id}"/></svg>`;
const fmt = n => Math.round(n).toLocaleString("en-GB");
const pct = p => `${Math.round(p * 100)}%`;
const hhmm = (base, min) => { const [h, m] = base.split(":").map(Number); const t = h * 60 + m + min; return `${String(Math.floor(t / 60) % 24).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`; };
const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const olab = o => { const y = +o.slice(0, 4), m = +o.slice(5, 7), d = +o.slice(8, 10); return `${DOW[new Date(Date.UTC(y, m - 1, d)).getUTCDay()]} ${d} ${MONTHS[m - 1]}, ${o.slice(11, 16)}`; };
const otime = o => o.slice(11, 16);
const fixture = t => `<span class="fixture" title="Wireframe stand-in, not real data">${t || "fixture"}</span>`;

const ORIGINS = RP.origins.map(o => o.origin);
const MON = "2026-11-30 07:00:00+01:00", RETRIED = "2026-12-01 07:00:00+01:00", FAILED = "2026-12-04 07:00:00+01:00";
const S = { tab: "replay", live: "ok", clock: "real", planOrigin: MON, decisions: {}, proposals: [], cur: {}, inputs: {}, seq: 0, evalFrom: "", llm: "openai", trace: "on", plan: "ready", step: 0, playing: false, sel: null,
  oi: ORIGINS.indexOf(MON), showCalm: false, evalCase: ORIGINS.indexOf(MON), logFilter: "all", who: "", why: "" };

/* ---------- atlas grid: the signature ---------- */
const BOX = { lo0: 2.212, lo1: 2.488, la0: 48.802, la1: 48.913 };
const COLS = "ABCDEFGH", NROWS = 6;
function square(la, lo) {
  const c = Math.min(7, Math.max(0, Math.floor((lo - BOX.lo0) / (BOX.lo1 - BOX.lo0) * 8)));
  const r = Math.min(NROWS - 1, Math.max(0, Math.floor((BOX.la1 - la) / (BOX.la1 - BOX.la0) * NROWS)));
  return COLS[c] + (r + 1);
}
const sqChip = (la, lo) => `<span class="sq">${square(la, lo)}</span>`;

/* ---------- map ---------- */
const KX = Math.cos(48.86 * Math.PI / 180), M = 22, MW = 900;
let V = BOX, MH = 0;
function setView(v) { V = v; MH = Math.round(MW * (V.la1 - V.la0) / ((V.lo1 - V.lo0) * KX)); }
setView(BOX);
const px = lo => M + (lo - V.lo0) / (V.lo1 - V.lo0) * MW;
const py = la => M + (V.la1 - la) / (V.la1 - V.la0) * MH;
const colLon = c => BOX.lo0 + c * (BOX.lo1 - BOX.lo0) / 8, rowLat = r => BOX.la1 - r * (BOX.la1 - BOX.la0) / NROWS;
let CLIP = "clip";
function mapBase(hl) {
  const W = MW + 2 * M, H = MH + 2 * M;
  let s = `<defs><clipPath id="${CLIP}"><rect x="${M}" y="${M}" width="${MW}" height="${MH}"/></clipPath></defs><rect x="0" y="0" width="${W}" height="${H}" fill="var(--frame)" rx="4"/>`;
  s += `<rect x="${M}" y="${M}" width="${MW}" height="${MH}" fill="var(--map-ground)" stroke="#dfe2e8"/><g clip-path="url(#${CLIP})">`;
  for (const a of ARR) {
    const d = a.p.map((p, i) => (i ? "L" : "M") + px(p[0]).toFixed(1) + " " + py(p[1]).toFixed(1)).join("") + "Z";
    s += `<path d="${d}" fill="var(--arr-fill)" stroke="var(--arr-line)" stroke-width="1" stroke-dasharray="5 3" stroke-opacity=".6"/>`;
  }
  const hc = hl ? COLS.indexOf(hl[0]) : -1, hr = hl ? +hl.slice(1) - 1 : -1;
  const cx = c => Math.min(M + MW, Math.max(M, px(colLon(c)))), ry = r => Math.min(M + MH, Math.max(M, py(rowLat(r))));
  if (hc >= 0) s += `<rect x="${cx(hc)}" y="${ry(hr)}" width="${cx(hc + 1) - cx(hc)}" height="${ry(hr + 1) - ry(hr)}" fill="rgba(27,58,107,.06)" stroke="var(--action)" stroke-width="1.5"/>`;
  for (let c = 1; c < 8; c++) { const x = px(colLon(c)); if (x > M && x < M + MW) s += `<line x1="${x}" x2="${x}" y1="${M}" y2="${M + MH}" stroke="#d3d7de" stroke-width="1"/>`; }
  for (let r = 1; r < NROWS; r++) { const y = py(rowLat(r)); if (y > M && y < M + MH) s += `<line x1="${M}" x2="${M + MW}" y1="${y}" y2="${y}" stroke="#d3d7de" stroke-width="1"/>`; }
  s += `</g>`;
  const lab = (x, y, t, on) => `<text x="${x}" y="${y}" text-anchor="middle" dominant-baseline="central" font-size="13" font-weight="700" font-stretch="75%" fill="${on ? "#fff" : "var(--frame-ink)"}">${t}</text>`;
  for (let c = 0; c < 8; c++) {
    const a = cx(c), b = cx(c + 1); if (b - a < 8) continue;
    const x = (a + b) / 2, on = c === hc;
    if (on) s += `<rect x="${a}" y="0" width="${b - a}" height="${M}" fill="var(--action)"/><rect x="${a}" y="${M + MH}" width="${b - a}" height="${M}" fill="var(--action)"/>`;
    s += lab(x, M / 2, COLS[c], on) + lab(x, H - M / 2, COLS[c], on);
  }
  for (let r = 0; r < NROWS; r++) {
    const a = ry(r), b = ry(r + 1); if (b - a < 8) continue;
    const y = (a + b) / 2, on = r === hr;
    if (on) s += `<rect x="0" y="${a}" width="${M}" height="${b - a}" fill="var(--action)"/><rect x="${M + MW}" y="${a}" width="${M}" height="${b - a}" fill="var(--action)"/>`;
    s += lab(M / 2, y, r + 1, on) + lab(W - M / 2, y, r + 1, on);
  }
  return { W, H, s };
}
function svgMap(id, layers, hl, label) {
  CLIP = "clip-" + id; const b = mapBase(hl);
  return `<svg id="${id}" viewBox="0 0 ${b.W} ${b.H}" role="img" aria-label="${esc(label)}"><g class="base">${b.s}</g><g class="lay" clip-path="url(#${CLIP})">${layers}</g><g class="selg"></g></svg>`;
}
/* Vide = filled red dot, Plein = blue ring, below 20% = small grey dot (optional), selected = navy diamond */
function glyph(p, kind, r, op = 1) {
  const x = px(p.lo).toFixed(1), y = py(p.la).toFixed(1), at = `data-id="${p.id}" class="stn"`;
  if (kind === "vide") return `<circle ${at} cx="${x}" cy="${y}" r="${r}" fill="var(--vide)" fill-opacity="${op}" stroke="#fff" stroke-width="1.2"/>`;
  if (kind === "plein") return `<circle ${at} cx="${x}" cy="${y}" r="${r}" fill="#fff" stroke="var(--plein)" stroke-width="2.4" stroke-opacity="${op}"/>`;
  return `<circle ${at} cx="${x}" cy="${y}" r="1.8" fill="#8f96a3"/>`;
}
function riskLayers(points) { // points: {id, la, lo, pe, pf} with pe/pf in 0..1
  let calm = "", mid = "", hot = "";
  for (const p of points) {
    if (p.pe >= .5) hot += glyph(p, "vide", 5.5);
    else if (p.pf >= .5) hot += glyph(p, "plein", 5);
    else if (p.pe >= .2) mid += glyph(p, "vide", 3.6, .45);
    else if (p.pf >= .2) mid += glyph(p, "plein", 3.4, .45);
    else if (S.showCalm) calm += glyph(p, "calm");
  }
  return calm + mid + hot;
}
function selMark(svgId, p) {
  const svg = document.getElementById(svgId); if (!svg) return;
  const g = svg.querySelector(".selg"); g.innerHTML = "";
  if (!p) return;
  const x = px(p.lo), y = py(p.la);
  g.innerHTML = `<rect x="${x - 9}" y="${y - 9}" width="18" height="18" fill="none" stroke="var(--action)" stroke-width="2.6" transform="rotate(45 ${x} ${y})"/>`;
}
function hlSquareOn(svgId, p) {
  const svg = document.getElementById(svgId); if (!svg) return;
  CLIP = "clip-" + svgId; svg.querySelector(".base").innerHTML = mapBase(p ? square(p.la, p.lo) : null).s;
}
const keyHTML = (extra = "") => `<div class="legend">
  <span><i class="dot v"></i>Vide: 50% or more, runs out of bikes</span>
  <span><i class="dot p"></i>Plein: 50% or more, runs out of free docks</span>
  <span><i class="dot v" style="opacity:.45;width:8px;height:8px"></i>Paler: 20 to 50%</span>${extra}
  <span><i class="selmark"></i>Selected</span>
  <label><input type="checkbox" class="calm"${S.showCalm ? " checked" : ""}> Show stations below 20%</label></div>`;
function bindCalm(el, rerender) { el.querySelectorAll("input.calm").forEach(c => c.onchange = () => { S.showCalm = c.checked; rerender(); }); }

/* tooltip */
const tip = $("#tip");
function showTip(e, html) { tip.innerHTML = html; tip.hidden = false; tip.style.left = Math.min(e.clientX + 14, innerWidth - 300) + "px"; tip.style.top = (e.clientY + 14) + "px"; }
function hideTip() { tip.hidden = true; }
function bindMapHover(svg, byId, html, onPick) {
  if (!svg) return;
  svg.addEventListener("mousemove", e => { const t = e.target.closest(".stn"); if (!t) return hideTip(); const p = byId.get(+t.dataset.id); if (p) showTip(e, html(p)); });
  svg.addEventListener("mouseleave", hideTip);
  if (onPick) svg.addEventListener("click", e => { const t = e.target.closest(".stn"); if (t) onPick(+t.dataset.id); });
}

/* ---------- shell chips + wireframe strip ---------- */
function modelName(short) {
  if (S.llm === "mistral") return "Mistral Large 4";
  if (S.llm === "openai") return short ? "gpt-4.1 stand-in" : "OpenAI gpt-4.1 (stand-in for Mistral Large 4)";
  return "No model: greedy rule";
}
function chips() {
  const llm = S.llm === "mistral" ? `<span class="chip">${icon("check", 14)}Mistral Large 4</span>`
    : S.llm === "openai" ? `<span class="chip warn" title="No Mistral key yet: OpenAI gpt-4.1 stands in for Mistral Large 4">${icon("warn", 14)}OpenAI gpt-4.1, stand-in for Mistral</span>`
    : `<span class="chip warn">${icon("warn", 14)}No model key: greedy rule</span>`;
  const tr = S.trace === "on" ? `<span class="chip ok">${icon("check", 14)}Langfuse on</span>` : `<span class="chip warn">${icon("warn", 14)}Langfuse off</span>`;
  $("#chips").innerHTML = `<span class="chip opt">Timestral-123M</span><span class="chip opt">${icon("db", 14)}ClickHouse</span>${llm}${tr}`;
}
const WF = {
  live: [["live", "State", [["ok", "Feed up"], ["loading", "Forecasting"], ["down", "Feed down"]]], ["clock", "Clock", [["real", "Real"], ["example", "Example 05:10"]]]],
  plan: [["plan", "State", [["ready", "Normal"], ["loading", "Asking"], ["nomoves", "No legal moves"], ["timeout", "Timeout"], ["retrytimeout", "Retry timeout"], ["http", "HTTP error"], ["tracing", "Trace refused"]]],
    ["planOrigin", "Moment", [[MON, "Mon 07:00"], [RETRIED, "Tue 07:00, retried"], [FAILED, "Fri 07:00, fails twice"]]]],
};
function wf() {
  const rows = [...(WF[S.tab] || []), ["llm", "Model", [["openai", "OpenAI stand-in"], ["mistral", "Mistral key set"], ["none", "No key"]]], ["trace", "Langfuse", [["on", "On"], ["off", "Off"]]]];
  $("#wf").innerHTML = `<b>Wireframe controls</b>` + rows.map(([k, lab, opts]) => `<span>${lab}</span><span class="seg" role="group" aria-label="${lab}">${opts.map(([v, t]) => `<button data-k="${k}" data-v="${v}" aria-pressed="${S[k] === v}">${t}</button>`).join("")}</span>`).join("");
}
$("#wf").addEventListener("click", e => {
  const b = e.target.closest("button[data-k]"); if (!b) return;
  S[b.dataset.k] = b.dataset.v; // review controls only switch views; they never write proposals, decisions or log rows
  render();
});

/* ---------- tabs ---------- */
const tabs = [...document.querySelectorAll(".tab")];
tabs.forEach(t => t.addEventListener("click", () => go(t.getAttribute("aria-controls"))));
$(".tabs").addEventListener("keydown", e => {
  const i = tabs.findIndex(t => t.getAttribute("aria-controls") === S.tab);
  if (e.key === "ArrowRight" || e.key === "ArrowLeft") { const n = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length]; go(n.getAttribute("aria-controls")); n.focus(); }
});
function go(id) {
  S.tab = id; if (id !== "replay") pause(true);
  tabs.forEach(t => { const on = t.getAttribute("aria-controls") === id; t.setAttribute("aria-selected", on); t.tabIndex = on ? 0 : -1; });
  document.querySelectorAll(".panel").forEach(p => p.hidden = p.id !== id);
  try { history.replaceState(null, "", "#/" + id); } catch (_) { /* file:// */ }
  window.scrollTo(0, 0); render();
}

/* ========== (a) LIVE NOW ========== */
/* The only embedded snapshot is a recorded one (5 Dec 05:04). With the real clock it is past its window,
   so the default Live view is the "expired" state; the "Example clock 05:10" switch shows the success path. */
const nowClock = () => S.clock === "real" ? new Date() : new Date("2026-12-05T05:10:00+01:00");
const isoDate = s => new Date(s.replace(" ", "T"));
const ago = min => min < 90 ? `${Math.round(min)} min` : `${Math.floor(min / 60)} h ${String(Math.round(min % 60)).padStart(2, "0")} min`;
function renderLive() {
  const el = $("#live"); setView(BOX);
  if (!LV) { el.innerHTML = `<div class="call err">${icon("x")}No live data was embedded.</div>`; return; }
  const m = LV.meta, pts = LV.points;
  const asOf = otime(m.as_of), origin = otime(m.origin), end = hhmm(origin, 60);
  const now = nowClock(), ageMin = (now - isoDate(m.as_of)) / 60000, endT = new Date(isoDate(m.origin).getTime() + 3600e3);
  const leftMin = (endT - now) / 60000, expired = leftMin <= 0;
  const newV = pts.filter(p => p.b > 0 && p.pe >= .5), newP = pts.filter(p => p.d > 0 && p.pf >= .5);
  const empty = pts.filter(p => p.b === 0).length, full = pts.filter(p => p.d === 0 && p.b >= p.cap).length, fault = pts.filter(p => p.d === 0 && p.b < p.cap).length;
  const exTag = S.clock !== "real" ? ` ${fixture("recorded example, clock set to 05:10")}` : "";
  const prov = `<div class="prov"><b>Feed snapshot ${asOf}, ${ago(ageMin)} old</b> (the feed itself runs about 40 min behind the stations). Paris open data copy of the Velib' feed; the official feed refused us, HTTP 403. Forecast window ${origin} to ${end}, ${expired ? `<b>expired ${ago(-leftMin)} ago</b>` : `<b>${Math.round(leftMin)} min left</b>`}. ${fmt(m.forecast_stations)} stations; the ${Math.round(m.gap_slots / 4)} h gap before it counts as unknown, not as zero.</div>`;
  const reload = () => { S.live = "loading"; S.clock = "real"; render(); setTimeout(() => { if (S.live === "loading") { S.live = "ok"; render(); } }, 1600); }; // a fresh fetch, judged on the real clock
  const example = () => { S.live = "ok"; S.clock = "example"; render(); };
  const exBtn = `<button class="btn ghost" data-ex>Show the recorded example (05:04)</button>`;
  if (S.live === "down") {
    el.innerHTML = `<div class="head"><div><h1>Saturday 5 December, now</h1><p class="lead">No live forecast right now.</p></div></div>
    <div class="grid"><div class="sheet"><div class="body" style="padding:24px">
      <div class="call err">${icon("x")}<div><b>The live feed did not answer.</b> Velib' station feed: HTTP 403. Paris open data copy: timed out after 30 s.<br>We show nothing rather than old numbers dressed as live.</div></div>
      <div style="display:flex;gap:10px;margin-top:16px;flex-wrap:wrap"><button class="btn" id="retry">Try again</button><button class="btn ghost" data-go="replay">Watch last week's replay instead</button>${exBtn}</div>
      <p class="approx">Last successful snapshot: ${asOf}. Its map is not shown because it is stale.</p></div></div>
      <div class="sheet"><header><h2>What still works</h2></header><div class="body"><p class="sub" style="margin-top:0">Replay, plans and evaluation read the stored week in ClickHouse and do not need the feed.</p></div></div></div>`;
    el.querySelector("[data-go]").onclick = () => go("replay");
    $("#retry").onclick = reload; el.querySelector("[data-ex]").onclick = example;
    return;
  }
  if (S.live === "loading") {
    el.innerHTML = `<div class="head"><div><h1>Saturday 5 December</h1><p class="lead">Forecasting ${fmt(m.forecast_stations)} stations on the laptop CPU<span class="muted">, about 40 s</span></p>
      <p class="sub">Step 2 of 3: feed read (${fmt(m.feed_stations)} stations open) and added to ClickHouse. Timestral is running. Risks appear next.</p></div></div>
      <div class="grid"><div class="sheet">${keyHTML()}<div class="mapwrap">${svgMap("m-live", "", null, "Map, loading")}</div></div>
      <div class="stack"><div class="sheet"><header><h2>Vide: next to run out of bikes</h2></header><div class="body">${skelRows(4)}</div></div>
      <div class="sheet"><header><h2>Plein: next to run out of docks</h2></header><div class="body">${skelRows(4)}</div></div></div></div>`;
    return;
  }
  if (expired) {
    el.innerHTML = `<div class="head"><div><h1>Saturday 5 December, ${now.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Paris" })}</h1>
      <p class="lead">The last forecast expired at ${end}. No current flags.</p>
      <p class="sub">The snapshot from ${asOf} is ${ago(ageMin)} old, so its map and tables are not shown as live. Refresh to forecast the next hour, or open the replay.</p>
      <div style="display:flex;gap:10px;margin-top:12px;flex-wrap:wrap"><button class="btn" id="refresh">Refresh the live forecast</button><button class="btn ghost" data-go="replay">Watch last week's replay</button>${exBtn}</div></div>${prov}</div>`;
    el.querySelector("[data-go]").onclick = () => go("replay");
    $("#refresh").onclick = reload; el.querySelector("[data-ex]").onclick = example;
    return;
  }
  const quiet = !newV.length && !newP.length;
  el.innerHTML = `<div class="head"><div><h1>New flags at the 50% peak-slot cutoff, ${origin} to ${end}${exTag}</h1>
      <div class="pair" style="margin-top:6px">
        <div class="big"><i class="dot v" style="width:16px;height:16px"></i><span class="v">${newV.length}</span><span class="l">new Vide flags: may run out of bikes</span></div>
        <div class="big"><i class="dot p" style="width:16px;height:16px;border-width:3.5px"></i><span class="v">${newP.length}</span><span class="l">new Plein flags: may run out of free docks</span></div>
      </div>
      <p class="sub">${quiet ? `<b>No new flags at the 50% peak-slot cutoff before ${end}.</b> At 5 am the city is asleep; the demo starts on <a class="link" href="#/replay" data-go="replay">Replay last week</a>.` : `${newV.length + newP.length} stations not yet empty or full reach 50% in a 15-min slot.`}
      At snapshot ${asOf}, not counted above: ${empty} empty, ${full} full, ${fault} other no-dock (dock fault?).</p></div>${prov}</div>
    <div class="grid">
      <div class="sheet">${keyHTML(`<span><i style="width:6px;height:6px;background:var(--ink);display:inline-block"></i>Empty or no dock at snapshot (not a forecast)</span>`)}<div class="mapwrap">${svgMap("m-live", liveLayers(pts), null, "Map of Paris with Vide and Plein stations")}</div></div>
      <div class="stack">
        <div class="sheet"><header><h2><i class="dot v"></i> Vide: closest to running out of bikes</h2></header><div class="body">${riskTable(pts, "pe", 4, empty)}</div></div>
        <div class="sheet"><header><h2><i class="dot p"></i> Plein: closest to running out of docks</h2></header><div class="body">${riskTable(pts, "pf", 4, full, fault)}</div></div>
      </div></div>`;
  el.querySelectorAll("[data-go]").forEach(a => a.onclick = e => { e.preventDefault(); go("replay"); });
  bindCalm(el, renderLive);
  const byId = new Map(pts.map(p => [p.id, p]));
  bindMapHover($("#m-live"), byId, liveTip);
  el.querySelectorAll("tbody").forEach(tb => {
    tb.addEventListener("mouseover", e => { const tr = e.target.closest("tr[data-id]"); if (!tr) return; const p = byId.get(+tr.dataset.id); hlSquareOn("m-live", p); selMark("m-live", p); });
    tb.addEventListener("mouseleave", () => { hlSquareOn("m-live", null); selMark("m-live", null); });
  });
}
function liveLayers(pts) { // stations already empty or with no free dock are not forecast flags: small black squares
  let s = riskLayers(pts.filter(p => p.b > 0 && p.d > 0));
  for (const p of pts) if (p.b === 0 || p.d === 0) s += `<rect class="stn" data-id="${p.id}" x="${px(p.lo) - 2.5}" y="${py(p.la) - 2.5}" width="5" height="5" fill="var(--ink)"/>`;
  return s;
}
function liveTip(p) {
  return `${sqChip(p.la, p.lo)} <b>${esc(p.n)}</b><br>At snapshot: ${p.b} bikes, ${p.d} free docks${p.d === 0 && p.b < p.cap ? " (dock fault?)" : ""}<br>In 60 min: ${Math.round(p.q10)} to ${Math.round(p.q90)} bikes, most likely ${Math.round(p.q50)}<br>Peak 15-min risk, no bikes: ${pct(p.pe)} · no docks: ${pct(p.pf)}`;
}
function rng(a, b, unit) { a = Math.max(0, Math.round(a)); b = Math.max(0, Math.round(b)); return a === b ? `${a} ${unit}` : `${a} to ${b} ${unit}`; }
function riskTable(pts, key, n, already, fault) {
  const have = p => key === "pe" ? p.b : p.d;
  const rows = pts.filter(p => have(p) > 0).sort((a, b) => b[key] - a[key] || have(a) - have(b)).slice(0, n);
  const unit = key === "pe" ? "bikes" : "docks";
  return `<p class="muted" style="margin:0 0 2px;font-size:.76rem">Not yet ${key === "pe" ? "empty" : "full"}, highest risk first. At snapshot: ${already} ${key === "pe" ? "empty" : "full"}${fault ? `, ${fault} other no-dock` : ""}.</p>
    <table class="tight"><colgroup><col style="width:50px"><col><col style="width:52px"><col style="width:92px"><col style="width:64px"></colgroup>
    <thead><tr><th>Square</th><th>Station</th><th class="n">${unit} now</th><th class="n">in 60 min</th><th class="n" style="white-space:normal;line-height:1.15" title="Highest of the four 15-minute slot scores in the next hour">Peak 15-min risk</th></tr></thead><tbody>` +
    rows.map(p => `<tr class="pick" data-id="${p.id}"><td>${sqChip(p.la, p.lo)}</td><td class="name" title="${esc(p.n)}">${esc(p.n)}</td>
    <td class="n">${have(p)}</td><td class="n range">${key === "pe" ? rng(p.q10, p.q90, unit) : rng(p.cap - p.q90, p.cap - p.q10, unit)}</td>
    <td class="n pct">${pct(p[key])}</td></tr>`).join("") + `</tbody></table>`;
}
const skelRows = n => Array.from({ length: n }, () => `<div class="skel" style="height:22px;margin:8px 0"></div>`).join("");

/* ========== (b) REPLAY: one frozen cohort, the backtest run ========== */
let timer = null;
const REVEAL = [[0, "Forecast"], [2, "+30 min"], [4, "+60 min, result"], [8, "+2 h"]];
function play() { if (S.step >= 8) S.step = 0; S.playing = true; clearInterval(timer); timer = setInterval(() => { if (S.step < 8) { S.step++; renderReplay(); } else pause(); }, 800); renderReplay(); }
function pause(silent) { S.playing = false; clearInterval(timer); if (!silent && S.tab === "replay") renderReplay(); }
function stationsAt(o) { return RP.stations.map((s, i) => ({ ...s, pe: o.pe[i] / 100, pf: o.pf[i] / 100 })); }
function renderReplay() {
  const el = $("#replay"); setView(BOX);
  const o = RP.origins[S.oi], t0 = otime(o.origin), step = S.step, clock = hhmm(t0, step * 15), revealed = step >= 4;
  const ph = EV.per_origin_hits[S.oi];
  const pts = stationsAt(o), byId = new Map(pts.map(p => [p.id, p]));
  const flagged = o.flagged.map(f => ({ ...byId.get(f.id), ...f }));
  const soFar = flagged.filter(f => f.hit && f.ze <= Math.min(step, 4)).length;
  if (!S.sel || !o.bands[S.sel]) S.sel = flagged[0].id;
  const phase = step === 0 ? `Forecast made at ${t0}. Outcome hidden.` : step < 4 ? `Watching: ${soFar} of 30 so far` : step === 4 ? `${hhmm(t0, 60)}: result` : `After the hour; the score was fixed at ${hhmm(t0, 60)}`;
  const rec = AG[o.origin] && AG[o.origin].llm;
  const toPlan = !revealed ? "" : rec ? `<div style="margin-top:10px"><button class="btn sm" id="toplan">Review the plan for this moment</button></div>`
    : `<p class="approx">No recorded LLM plan for this moment; the Plan tab would show the greedy plan, labelled.</p>`;
  const foot = `<p class="approx">This is the frozen backtest's scored cohort (run ${EV.backtest.run_id || "of 5 Dec"}). It keeps stations with bikes at the forecast moment and at least one reading in the four scored 15-min slots (<code>eligible</code> in videplein/backtest.py); that set aside 100 rows with bikes but no reading, over the 28 moments. Live alerts do not use this filter. Times are slot ends: the 07:00 to 07:15 slot (stored as 07:00) shows as 07:15, and “empty by 07:30” means a zero reading in the slot ending 07:30.</p>`;
  const head = revealed
    ? `<p class="lead"><span class="v">${o.hits}</span> of 30 flagged stations ran out of bikes by ${hhmm(t0, 60)}. ${o.positives} ran out in the scored cohort.</p><p class="sub">Picking the 30 with the fewest bikes caught ${ph.hits.persistence}; same time last week, ${ph.hits.seasonal_week}; a random 30, ${ph.hits.random}. 30 flags cannot catch all ${o.positives}.</p>${toPlan}`
    : `<p class="lead">30 stations flagged at ${t0}.${step ? ` ${soFar} of 30 so far.` : ""} Result at ${hhmm(t0, 60)}.</p><p class="sub">Forecast scores were fixed at ${t0}. The replay ranks the backtest's scored cohort, which keeps stations with bikes at ${t0} and at least one reading in the next hour.</p>`;
  el.innerHTML = `<div class="sheet rtop" style="margin-top:4px">
      <div class="picker"><label class="field" style="grid-template-columns:auto auto;align-items:center;gap:8px">Forecast moment<select id="om">${ORIGINS.map((x, i) => `<option value="${i}"${i === S.oi ? " selected" : ""}>${olab(x)}</option>`).join("")}</select></label></div>
      <div class="reveal"><button class="btn sm" id="pl">${icon(S.playing ? "pause" : "play", 14)}${S.playing ? "Pause" : "Play"}</button>
        ${REVEAL.map(([k, t]) => `<button class="btn ghost sm" data-step="${k}" aria-pressed="${step === k}">${hhmm(t0, k * 15)} ${t}</button>`).join("")}
        <span class="clock" aria-live="polite">${clock}</span><span class="phase">${phase}</span></div></div>
    <div class="head"><div>${head}</div></div>
    <div class="grid"><div class="sheet">${keyHTML(`<span><svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="5.5" fill="var(--vide)" stroke="var(--ink)" stroke-width="2"/></svg>Top-30 alert (any score)</span><span><svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="5.5" fill="var(--vide)" stroke="var(--ink)" stroke-width="2"/><circle cx="7" cy="7" r="2.6" fill="var(--ink)"/></svg>Alert, hit zero</span>${revealed ? `<span><i class="dot k" style="width:6px;height:6px"></i>Ran out, not flagged</span>` : ""}`)}<div class="mapwrap" id="rmap"></div></div>
      <div class="stack"><div class="sheet"><header><h2>The 30 flagged at ${t0}</h2><span class="hint">click a row for its forecast band</span></header><div class="body" style="max-height:236px;overflow:auto;padding-top:4px" id="rtab"></div></div>
      <div class="sheet"><header><h2 id="bt"></h2></header><div class="body" id="band"></div></div></div></div>${foot}`;
  $("#om").onchange = e => { S.oi = +e.target.value; S.step = 0; S.sel = null; pause(true); renderReplay(); };
  $("#pl").onclick = () => S.playing ? pause() : play();
  const tp = $("#toplan"); if (tp) tp.onclick = () => { S.planOrigin = o.origin; S.plan = "ready"; go("plan"); };
  el.querySelectorAll("[data-step]").forEach(b => b.onclick = () => { pause(true); S.step = +b.dataset.step; renderReplay(); });
  bindCalm(el, renderReplay);
  // map: forecast layer, then flags; a black centre once a flagged station hits zero; others that ran out after the reveal
  const fset = new Set(o.flagged.map(f => f.id));
  let lay = riskLayers(pts.filter(p => !fset.has(p.id)));
  if (revealed) for (const [i] of o.went) { const p = pts[i]; if (!fset.has(p.id)) lay += `<circle class="stn" data-id="${p.id}" cx="${px(p.lo)}" cy="${py(p.la)}" r="2.6" fill="var(--ink)"/>`; }
  for (const f of flagged) {
    lay += `<circle class="stn" data-id="${f.id}" cx="${px(f.lo)}" cy="${py(f.la)}" r="6.5" fill="var(--vide)" stroke="var(--ink)" stroke-width="2"/>`;
    if (f.hit && f.ze <= Math.min(step, 4)) lay += `<circle class="stn" data-id="${f.id}" cx="${px(f.lo)}" cy="${py(f.la)}" r="3" fill="var(--ink)"/>`;
  }
  const sel = byId.get(S.sel);
  $("#rmap").innerHTML = svgMap("m-rep", lay, square(sel.la, sel.lo), "Replay map");
  selMark("m-rep", sel);
  bindMapHover($("#m-rep"), byId, p => replayTip(p, fset.has(p.id) ? flagged.find(f => f.id === p.id) : null, step, t0), id => { if (o.bands[id]) { S.sel = id; renderReplay(); } });
  // table
  $("#rtab").innerHTML = `<table><colgroup><col style="width:46px"><col><col style="width:50px"><col style="width:74px"><col style="width:118px"></colgroup><thead><tr><th>Sq.</th><th>Station</th><th class="n">${t0}</th><th class="n">${hhmm(t0, 60)} fcst</th><th>outcome</th></tr></thead><tbody>` +
    flagged.map(p => { const b = o.bands[p.id];
      const st = p.hit && p.ze <= Math.min(step, 4) ? `<span class="st">${icon("check", 14)}empty by ${hhmm(t0, p.ze * 15)}</span>` : revealed ? `<span class="st muted">${icon("x", 14)}did not</span>` : `<span class="muted">watching</span>`;
      return `<tr class="pick${p.id === S.sel ? " sel" : ""}" data-id="${p.id}" tabindex="0"><td>${sqChip(p.la, p.lo)}</td><td class="name" title="${esc(p.n)}">${esc(p.n)}</td><td class="n">${p.b}</td>
      <td class="n range">${b ? `${Math.round(b.q10[3])} to ${Math.round(b.q90[3])}` : ""}</td><td>${st}</td></tr>`; }).join("") + `</tbody></table>`;
  const tb = $("#rtab tbody"), pick = e => { const tr = e.target.closest("tr[data-id]"); if (tr) { S.sel = +tr.dataset.id; renderReplay(); } };
  tb.onclick = pick; tb.onkeydown = e => { if (e.key === "Enter") pick(e); };
  const selRow = $("#rtab tr.sel"); if (selRow) selRow.scrollIntoView({ block: "nearest" });
  const sf = flagged.find(f => f.id === S.sel);
  $("#bt").innerHTML = `${sqChip(sel.la, sel.lo)} ${esc(sel.n)}`;
  $("#band").innerHTML = bandChart(o.bands[S.sel], sf.b, sf.cap, step, t0) + `<p class="cap">Real bikes shown up to ${clock}. The shaded range (10th to 90th percentile) held the real count ${pct(EV.backtest.coverage_q10_q90)} of the time over the week.</p>`;
}
function replayTip(p, f, step, t0) {
  const out = f && f.hit && f.ze <= Math.min(step, 4) ? `<br><b>Empty by ${hhmm(t0, f.ze * 15)}</b>` : "";
  return `${sqChip(p.la, p.lo)} <b>${esc(p.n)}</b>${f ? `<br>${t0}: ${f.b} bikes of ${f.cap}<br>Flagged for the dispatcher` : ""}<br>Peak 15-min risk, no bikes: ${pct(p.pe)}${out}`;
}
function bandChart(b, now, cap, step, t0) {
  const W = 560, H = 190, L = 34, Rr = 14, T = 14, B = 28, n = 9, x = i => L + (W - L - Rr) * i / (n - 1);
  const top = Math.max(6, cap || 0, now, ...b.q90, ...b.actual.filter(v => v != null));
  const y = v => T + (H - T - B) * (1 - v / top);
  let s = "";
  [0, Math.round(top / 2), Math.round(top)].forEach(v => { s += `<line x1="${L}" x2="${W - Rr}" y1="${y(v)}" y2="${y(v)}" stroke="${v === 0 ? "var(--vide)" : "#e7e9ee"}" stroke-width="${v === 0 ? 1.5 : 1}"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="#5f6673">${v}</text>`; });
    if (cap && cap <= top) s += `<line x1="${L}" x2="${W - Rr}" y1="${y(cap)}" y2="${y(cap)}" stroke="var(--plein)" stroke-width="1.5"/><text x="${W - Rr}" y="${y(cap) + 13}" text-anchor="end" font-size="11" font-weight="600" fill="var(--plein)">full: no free dock (${cap})</text>`;
  const band = b.q90.map((v, k) => `${x(k + 1)},${y(v)}`).join(" ") + " " + b.q10.map((v, k) => `${x(k + 1)},${y(v)}`).reverse().join(" ");
  s += `<polygon points="${x(0)},${y(now)} ${band}" fill="var(--vide-wash)"/>`;
  s += `<polyline points="${x(0)},${y(now)} ${b.q50.map((v, k) => `${x(k + 1)},${y(v)}`).join(" ")}" fill="none" stroke="var(--vide)" stroke-width="2" stroke-dasharray="4 3"/>`;
  s += `<line x1="${x(4)}" x2="${x(4)}" y1="${T}" y2="${H - B}" stroke="#b9bfca" stroke-dasharray="2 3"/><text x="${x(4) + 4}" y="${H - B - 6}" font-size="11" fill="#5f6673">score fixed</text>`;
  const shown = b.actual.slice(0, step).map((v, k) => v == null ? null : `${x(k + 1)},${y(v)}`).filter(Boolean);
  s += `<polyline points="${x(0)},${y(now)} ${shown.join(" ")}" fill="none" stroke="var(--ink)" stroke-width="2.5"/>`;
  const k = Math.min(step, 8), last = k ? b.actual[k - 1] : now;
  if (last != null) s += `<circle cx="${x(k)}" cy="${y(last)}" r="4.5" fill="var(--ink)" stroke="#fff" stroke-width="2"/>`;
  [0, 2, 4, 6, 8].forEach(i => s += `<text x="${x(i)}" y="${H - 8}" text-anchor="${i === 0 ? "start" : i === 8 ? "end" : "middle"}" font-size="11" fill="#5f6673">${hhmm(t0, i * 15)}</text>`);
  return `<div class="legend" style="padding:0 0 6px"><span><svg width="22" height="10"><line x1="0" x2="22" y1="5" y2="5" stroke="var(--ink)" stroke-width="2.5"/></svg>Real bikes</span><span><svg width="22" height="10"><line x1="0" x2="22" y1="5" y2="5" stroke="var(--vide)" stroke-width="2" stroke-dasharray="4 3"/></svg>Forecast, median</span><span><svg width="22" height="10"><rect width="22" height="10" fill="var(--vide-wash)"/></svg>Forecast, 10 to 90%</span><span><svg width="22" height="10"><line x1="0" x2="22" y1="5" y2="5" stroke="var(--vide)" stroke-width="1.5"/></svg>No bikes</span></div>
    <svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Forecast band and actual bikes">${s}</svg>`;
}

/* ========== (c) PLAN AND APPROVE: every Ask is a fresh agent run (D4) ========== */
/* A proposal = one agent.propose() call (or one greedy-rule plan). Each Ask makes a new id; the validator
   retry stays under that id. Decisions, inputs, receipt, what-if and log rows are keyed by the id.
   In the wireframe the content of a fresh run is the recorded answer for that moment, labelled as an example. */
const pid = s => { let h = 2166136261; for (const c of s) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return (h >>> 0).toString(16).padStart(8, "0"); };
const EXAMPLE = "example of a fresh run (recorded 05 Dec 04:50)";
const drops = t => t.stops.filter(s => s.action === "drop");
const touched = A => new Set(A.moves.flatMap(m => [m.from_id, m.to_id]));
const traceTail = " (sign-in needed)";
function newProposal(origin, kind, why) {   // what agent.propose (or the greedy rule) returns, logged as "proposed"/"invalid"
  S.seq += 1;
  const A = AG[origin][kind], id = pid(`${origin}|${kind}|${S.seq}`);
  const p = { id, seq: S.seq, origin, kind, A, status: kind === "greedy" ? "proposed" : A.status, why: why || "",
    model: kind === "greedy" ? "greedy rule" : "openai:gpt-4.1", traced: kind !== "greedy", example: kind !== "greedy",
    traceUrl: kind !== "greedy" && !S.proposals.some(q => q.A === A) ? A.trace_url : null, at: hhmm(otime(origin), 1 + S.seq % 3) };
  S.proposals.push(p); S.cur[origin] = id; S.plan = "ready";
  return p;
}
const curP = () => S.proposals.find(p => p.id === S.cur[S.planOrigin]) || null;
const inputs = id => (S.inputs[id] = S.inputs[id] || { who: "", phrase: "", why: "" });
function planView() {
  if (S.llm === "mistral") return "preview";
  if (S.trace !== "on") return "notrace";            // D5: no Langfuse, no planning
  if (S.plan !== "ready") return S.plan;              // loading, nomoves, timeout, http, tracing
  const p = curP();
  if (!p) return "empty";
  if (p.status === "invalid") return "failed";
  const d = S.decisions[p.id];
  return d ? d.event : "proposed";
}
function ask() { // the Ask button: loading, then a new proposal
  S.plan = "loading"; render();
  setTimeout(() => { if (S.plan === "loading") { newProposal(S.planOrigin, S.llm === "none" ? "greedy" : "llm"); render(); } }, 1200);
}
function decide(p, event) { // only the Approve and Reject buttons call this
  const f = inputs(p.id);
  S.decisions[p.id] = { id: p.id, event, who: f.who.trim(), why: f.why.trim(), at: hhmm(otime(p.origin), 2 + S.seq % 3) };
}
function renderPlan() {
  const el = $("#plan"), o = S.planOrigin, view = planView(), p = curP(), t0 = otime(o), none = AG[o].none;
  const A = view === "preview" ? AG[MON].llm : p ? p.A : null;
  const showMoves = A && ["proposed", "approved", "rejected", "preview"].includes(view);
  const moves = showMoves ? A.moves : AG[o].llm.moves.length ? AG[o].llm.moves : AG[o].greedy.moves;
  const ends = moves.flatMap(m => [[m.from_lat, m.from_lon], [m.to_lat, m.to_lon]]);
  if (ends.length) setView({ lo0: Math.min(...ends.map(e => e[1])) - .02, lo1: Math.max(...ends.map(e => e[1])) + .02, la0: Math.min(...ends.map(e => e[0])) - .012, la1: Math.max(...ends.map(e => e[0])) + .012 });
  const oi = ORIGINS.indexOf(view === "preview" ? MON : o), pts = stationsAt(RP.origins[oi]), byId = new Map(pts.map(q => [q.id, q]));
  let lay = riskLayers(pts);
  if (showMoves) {
    const stopIdx = new Map(); A.trucks.forEach(t => drops(t).forEach((s, i) => stopIdx.set(s.move_id, [t.truck, i + 1])));
    for (const m of A.moves) {
      const [t, i] = stopIdx.get(m.move_id) || [1, 0];
      const x1 = px(m.from_lon), y1 = py(m.from_lat), x2 = px(m.to_lon), y2 = py(m.to_lat);
      lay += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="var(--action)" stroke-width="3" stroke-linecap="round"/><circle cx="${x1}" cy="${y1}" r="4" fill="#fff" stroke="var(--action)" stroke-width="2"/>`;
      lay += `<circle cx="${x2}" cy="${y2}" r="12" fill="${t === 1 ? "var(--action)" : "#fff"}" stroke="var(--action)" stroke-width="2"/><text x="${x2}" y="${y2 + 4.5}" text-anchor="middle" font-size="13" font-weight="800" fill="${t === 1 ? "#fff" : "var(--action)"}">${i}</text>`;
    }
  }
  const cands = view === "nomoves" ? 0 : AG[o].llm.candidates;
  el.innerHTML = `<div class="head"><div>${planHead(view, p, A, t0)}<p class="sub">${olab(view === "preview" ? MON : o)} (replay of the held-out week). Code found <b>${cands} legal moves</b> (a donor with spare bikes within 1.5 km)${view === "nomoves" ? ` ${fixture()}` : ""}; the model may only pick from them. Budget: 2 trucks, 3 moves each.</p></div></div>
    <div class="grid"><div class="sheet">${showMoves ? `<div class="legend"><span><svg width="22" height="10"><line x1="0" x2="22" y1="5" y2="5" stroke="var(--action)" stroke-width="3"/></svg>Truck move, donor (small ring) to station</span><span><span class="stopn">1</span>Truck 1 drop order</span><span><span class="stopn t2">1</span>Truck 2</span><span><i class="dot v"></i>Vide forecast at ${t0}</span></div>` : keyHTML()}
      <div class="mapwrap">${svgMap("m-plan", lay, null, "Plan map")}</div></div>
    <div class="stack">${planPanel(view, o, p, A, none, t0)}</div></div>`;
  bindMapHover($("#m-plan"), byId, q => `${sqChip(q.la, q.lo)} <b>${esc(q.n)}</b><br>Peak 15-min risk, no bikes: ${pct(q.pe)}`);
  bindCalm(el, renderPlan);
  const ap = $("#approve");
  if (ap && p) {
    const f = inputs(p.id), who = $("#who"), phrase = $("#phrase"), why = $("#why"), rj = $("#reject");
    who.value = f.who; phrase.value = f.phrase; why.value = f.why;
    // approval.decide compares typed.strip() to "approve {id}": spaces at the ends are ignored, case is not
    const check = () => { f.who = who.value; f.phrase = phrase.value; f.why = why.value; ap.disabled = !(f.who.trim() && f.phrase.trim() === `approve ${p.id}`); rj.disabled = !(f.who.trim() && f.why.trim()); };
    who.oninput = phrase.oninput = why.oninput = check; check();
    ap.onclick = () => { decide(p, "approved"); render(); };
    rj.onclick = () => { decide(p, "rejected"); render(); };
  }
  el.querySelectorAll("[data-plan]").forEach(b => b.onclick = () => {
    const to = b.dataset.plan;
    if (to === "ask") return ask();
    if (to === "greedy") { newProposal(o, "greedy", b.dataset.why); render(); }
  });
  el.querySelectorAll("[data-eval]").forEach(b => b.onclick = () => { S.evalCase = ORIGINS.indexOf(S.planOrigin); S.evalFrom = "plan"; go("eval"); });
  el.querySelectorAll("[data-goto]").forEach(b => b.onclick = () => go(b.dataset.goto));
}
function byLine(p) {
  if (p.kind === "greedy") return p.why ? esc(p.why) : "greedy rule, no model (no model key)";
  return `by OpenAI gpt-4.1 (stand-in for Mistral Large 4) · confidence ${p.A.confidence}`;
}
function planHead(view, p, A, t0) {
  const d = p && S.decisions[p.id];
  if (view === "approved") return `<p class="lead">Dry run of plan ${p.id} logged by ${esc(d.who)}.<br>Simulated no-bike minutes at the ${touched(A).size} stations it touches: <span class="v">${fmt(A.touched_without)}</span> to <span class="v">${fmt(A.touched_with)}</span>.</p>`;
  if (view === "rejected") return `<p class="lead">Plan ${p.id} rejected by ${esc(d.who)}. Nothing was sent; the plan stays in the log, stamped rejected.</p>`;
  if (view === "empty") return `<p class="lead">No plan yet for ${t0}.</p>`;
  if (view === "loading") return `<p class="lead">Asking ${modelName(true)} to choose from ${AG[S.planOrigin].llm.candidates} legal moves.</p>`;
  if (view === "nomoves") return `<p class="lead">No legal moves at this moment, so the model was not asked.</p>`;
  if (view === "timeout") return `<p class="lead">No plan: OpenAI did not answer within 120 s.</p>`;
  if (view === "http") return `<p class="lead">No plan: OpenAI answered with an HTTP error.</p>`;
  if (view === "tracing") return `<p class="lead">No plan: Langfuse is configured but refused this run's trace.</p>`;
  if (view === "notrace") return `<p class="lead">Planning is off: Langfuse is not configured.</p>`;
  if (view === "retrytimeout") return `<p class="lead">No plan: attempt 1 was rejected and the retry got no answer.</p>`;
  if (view === "failed") return `<p class="lead">No plan to approve: gpt-4.1's answer failed the validator twice.</p>`;
  if (view === "preview") return `<p class="lead">Layout preview only: how a Mistral plan would look. Not a run, not approvable.</p>`;
  return `<p class="lead">${A.moves.length} moves, ${A.bikes} bikes, 2 trucks${p.kind === "greedy" ? ", greedy rule" : ""}. Waiting for a person to decide.</p>`;
}
function traceLink(A, label, traced, url) {
  if (!traced || !A) return `<span class="st" style="color:var(--warn-ink)">${icon("warn", 14)}Not traced</span>`;
  url = url === undefined ? A.trace_url : url;
  if (!url) return `<span class="muted" style="font-size:.8rem">trace link appears after a real run</span>`;
  return `<a class="link" style="font-size:.84rem" href="${esc(url)}" target="_blank" rel="noopener">${icon("ext", 14)}${label || "Langfuse trace"}<span class="muted" style="font-weight:500">${traceTail}</span></a>`;
}
function attemptsList(p, A, view) {
  if (p && p.kind === "greedy") return `<ul class="attempts"><li><span class="who">Code only</span><span>Greedy rule: highest risk first, nearest donor, each receiver once. No language model, no trace.</span><span class="st" style="color:var(--ok)">${icon("check", 14)}valid</span></li></ul>`;
  const rows = A.rejected.map((r, i) => `<li><span class="who">Attempt ${i + 1}</span><span>gpt-4.1 answered; <b>validator rejected</b>: ${esc(r)}. The model was told why.</span><span class="st" style="color:var(--err-ink)">${icon("x", 14)}rejected</span></li>`);
  if (A.status === "proposed") rows.push(`<li><span class="who">Attempt ${A.attempts}</span><span>gpt-4.1 answered; validator: ${A.moves.length} of ${A.moves.length} moves legal, no receiver twice, no donor overdrawn.</span><span class="st" style="color:var(--ok)">${icon("check", 14)}passed</span></li>`);
  const link = view === "preview" ? `<span class="approx" style="margin:0">No trace: a preview is not a run.</span>` : traceLink(A, A.attempts > 1 ? "Langfuse trace, both attempts" : "Langfuse trace", p.traced, p.traceUrl);
  const note = view === "preview" ? "" : p.traced ? `One trace per run; it holds ${A.attempts === 1 ? "the call and its check" : "both calls and both checks"}.` : "Langfuse was off for this run.";
  return `<ul class="attempts">${rows.join("")}</ul><div style="display:flex;justify-content:space-between;gap:10px;align-items:baseline;flex-wrap:wrap;margin-top:4px"><span class="approx" style="margin:0">${note}</span>${link}</div>`;
}
function truckSummary(A, t0) {
  return `<div style="margin:8px 0 0">${A.trucks.map(t => { const last = Math.max(...drops(t).map(s => t.leave_by_min + s.eta_min));
    return `<p class="approx" style="margin:2px 0;color:${t.late_min ? "var(--err-ink)" : "var(--ink-2)"}">${t.late_min ? icon("warn", 13) + " " : ""}<b style="color:${t.late_min ? "var(--err-ink)" : "var(--ink)"}">Truck ${t.truck}</b>: ${t.bikes} bikes, starts ${hhmm(t0, t.leave_by_min)} at its first donor, last drop ${hhmm(t0, last)}, ${t.late_min ? `<b>${t.late_min} min late</b> for a deadline` : "every drop before its deadline"}.</p>`; }).join("")}
    <p class="approx" style="margin:2px 0 0">The clock starts at the first donor; the depot leg is not modelled.</p></div>`;
}
function quote(p, A) {
  if (p && p.kind === "greedy") return "";
  return `<p class="clamp" style="margin:8px 0 0;font-size:.84rem;line-height:1.4" title="${esc(A.rationale)}">“${esc(A.rationale)}”</p><p class="approx" style="margin-top:2px">The model's own words: OpenAI gpt-4.1.</p>`;
}
function routes(A, t0) {
  return A.trucks.map(t => `<div class="route"><h3>Truck ${t.truck}<span class="muted" style="font-weight:500;font-size:.76rem">leave by <b style="color:var(--ink)">${hhmm(t0, t.leave_by_min)}</b> · ${t.bikes} bikes · ${t.road_km.toFixed(1)} km · ${t.late_min ? `<b style="color:var(--err-ink)">${t.late_min} min late</b>` : "on time"}</span></h3>
    <table class="rt"><colgroup><col style="width:30px"><col><col><col style="width:40px"><col style="width:54px"><col style="width:96px"></colgroup><thead><tr><th>#</th><th>From (donor)</th><th>To (at risk)</th><th class="n">bikes</th><th class="n">arrive</th><th class="n">due</th></tr></thead><tbody>` +
    drops(t).map((st, i) => { const m = A.moves.find(x => x.move_id === st.move_id); return `<tr><td><span class="stopn${t.truck === 2 ? " t2" : ""}">${i + 1}</span></td><td class="name" title="${esc(m.from_name)}">${sqChip(m.from_lat, m.from_lon)} ${esc(m.from_name)}</td><td class="name" title="${esc(m.to_name)}">${sqChip(m.to_lat, m.to_lon)} ${esc(m.to_name)}</td><td class="n">${st.bikes}</td><td class="n"><b>${hhmm(t0, t.leave_by_min + st.eta_min)}</b></td><td class="n">${st.deadline_min >= 120 ? `<span class="muted" style="font-size:.74rem;white-space:nowrap" title="Not forecast to run out within the 2 h horizon">not within 2 h</span>` : hhmm(t0, st.deadline_min)}</td></tr>`; }).join("") + `</tbody></table></div>`).join("");
}
function whatIf(p, A, o, none, t0) {
  const n = touched(A), recv = new Set(A.moves.map(m => m.to_id)).size, don = n.size - recv;
  const arrivals = A.trucks.flatMap(t => drops(t).map(s => t.leave_by_min + s.eta_min)).sort((a, b) => a - b);
  return `<div class="whatif-c" id="whatif" style="margin-top:10px;border-top:1px solid var(--rule);padding-top:10px">
    <h3 style="margin:0 0 6px;font-size:.86rem">What would plan ${p.id} have changed? <span class="muted" style="font-weight:500">simulate.replay on these ${A.moves.length} moves, ${t0} to ${hhmm(t0, 120)}</span></h3>
    <div style="display:grid;grid-template-columns:auto 1fr;gap:6px 16px;align-items:baseline">
      <div class="wi"><div class="v">${fmt(A.touched_without)} <small>to</small> ${fmt(A.touched_with)}</div></div>
      <div class="approx" style="margin:0"><i class="dot v"></i> no-bike station-minutes at the ${n.size} stations it touches (${recv} receivers, ${don} donors). Includes ${fmt(A.donor_min)} min at donors it emptied.</div>
      <div style="grid-column:1 / -1;font-size:.86rem"><b>Whole network, no bikes:</b> ${fmt(none.zero_bike_min)} <small>no action</small> · ${fmt(A.zero_bike_min)} <small>this plan</small>. <span class="muted">No free dock: ${fmt(none.no_dock_min)} · ${fmt(A.no_dock_min)}. Other plans for this moment: Evaluation.</span></div>
      <p class="approx" style="grid-column:1 / -1;margin:0;border-left:3px solid var(--warn-line);padding-left:8px"><b>Best case:</b> all moves simulated from ${hhmm(t0, 15)}; the trucks would really arrive ${hhmm(t0, arrivals[0])} to ${hhmm(t0, arrivals[arrivals.length - 1])}. Riders unchanged: it counts minutes with zero bikes, not trips.</p></div></div>`;
}
function planPanel(view, o, p, A, none, t0) {
  const cands = AG[o].llm.candidates;
  if (view === "empty") return `<div class="sheet"><header><h2>Plan</h2></header><div class="body">
    <p style="margin:0 0 12px">Each request is a fresh run with its own plan id. The model picks moves from the ${cands} that code already proved possible, then explains. A validator re-checks every number. Nothing moves until a person approves.</p>
    <button class="btn" data-plan="ask">Ask ${S.llm === "none" ? "for the greedy plan" : modelName(true)}</button></div></div>`;
  if (view === "loading") return `<div class="sheet"><header><h2>Plan</h2><span class="hint">usually 5 to 15 s, gives up after 120 s</span></header><div class="body">
    <div class="call info">${icon("info")}<div>Sent ${cands} legal moves to <b>${modelName()}</b>. Trace opened in Langfuse.</div></div>${skelRows(4)}
    <p class="approx">No Cancel button: the app cannot discard a call already in flight. It stops waiting after 120 s (the HTTP timeout in agent.py).</p></div></div>`;
  if (view === "nomoves") return `<div class="sheet"><header><h2>Plan</h2><span class="stamp dry">no legal moves</span> ${fixture()}</header><div class="body">
    <div class="call info">${icon("info")}<div><b>Code found 0 legal moves.</b> No station within 1.5 km of an at-risk station has spare bikes, so there is nothing to choose from. The model was not called; nothing is logged and there is no trace.</div></div>
    <p class="approx">Fixture: none of the 28 recorded moments had zero candidates (fewest: ${Math.min(...ORIGINS.map(x => AG[x].llm.candidates))}).</p></div></div>`;
  if (view === "notrace") return `<div class="sheet"><header><h2>Plan</h2><span class="stamp dry">planning off</span></header><div class="body">
    <div class="call warn">${icon("warn")}<div><b>Langfuse is off: planning is disabled so every plan has a trace.</b> Set LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY and restart. Replay and Evaluation still work.</div></div>
    <div style="display:flex;gap:10px;margin-top:12px;flex-wrap:wrap"><button class="btn" disabled>Ask ${modelName(true)}</button><button class="btn ghost" data-goto="eval">Open Evaluation</button></div></div></div>`;
  if (view === "retrytimeout") { const R = AG[RETRIED].llm; return `<div class="sheet"><header><h2>Plan</h2><span class="stamp inv">no answer</span> ${fixture()}</header><div class="body">
    <ul class="attempts"><li><span class="who">Attempt 1</span><span>gpt-4.1 answered; <b>validator rejected</b>: ${esc(R.rejected[0])}. The model was told why.</span><span class="st" style="color:var(--err-ink)">${icon("x", 14)}rejected</span></li>
    <li><span class="who">Attempt 2</span><span>no answer (timeout after 120 s). No HTTP status: there was no response.</span><span class="st" style="color:var(--err-ink)">${icon("x", 14)}timeout</span></li></ul>
    <div class="call err" style="margin-top:10px">${icon("x")}<div>No valid plan from this run. The rejected attempt stays in its trace; nothing to approve.</div></div>
    <div style="display:flex;gap:10px;margin-top:12px;flex-wrap:wrap"><button class="btn" data-plan="ask">Try again (new run)</button><button class="btn ghost" data-plan="greedy" data-why="gpt-4.1 retry timed out; showing the greedy rule's plan">Show the greedy plan for ${t0}</button></div>
    <p class="approx">Fixture: attempt 1 is Tue 1 Dec's recorded rejection; no recorded run timed out.</p></div></div>`; }
  const fail = { timeout: ["no answer", "<b>Attempt 1: no answer from OpenAI within 120 s</b> (httpx timeout, so no HTTP status). The validator never ran.", "OpenAI timed out"],
    http: ["HTTP error", "<b>Attempt 1: OpenAI responded HTTP 429 (rate limited)</b>. The validator never ran.", "OpenAI returned an HTTP error"],
    tracing: ["trace refused", "<b>Langfuse is configured but refused this run's trace</b>, and runs must be traced, so the model was not called. Not a model failure.", "Langfuse refused the trace"] }[view];
  if (fail) return `<div class="sheet"><header><h2>Plan</h2><span class="stamp inv">${fail[0]}</span> ${fixture()}</header><div class="body">
    <div class="call err">${icon("x")}<div>${fail[1]} No proposal id, nothing to approve.</div></div>
    <div style="display:flex;gap:10px;margin-top:12px;flex-wrap:wrap"><button class="btn" data-plan="ask">Try again (new run)</button><button class="btn ghost" data-plan="greedy" data-why="${fail[2]}; showing the greedy rule's plan">Show the greedy plan for ${t0}</button></div>
    <p class="approx">Fixture: no recorded failed call, so no trace link. The app shows one only if the failed run opened a trace.</p></div></div>`;
  if (view === "failed") return `<div class="sheet"><header><h2>Plan ${p.id}</h2><span class="stamp inv">invalid ×2</span> ${fixture(EXAMPLE)}<span class="hint">${byLine(p)}</span></header><div class="body">
    ${attemptsList(p, A, view)}
    <div class="call err" style="margin-top:10px">${icon("x")}<div><b>Rejected twice; counted as no moves.</b> Logged once as <i>invalid</i> under ${p.id} with both reasons. This happened at 4 of 28 recorded moments.</div></div>
    <div style="display:flex;gap:10px;margin-top:12px;flex-wrap:wrap"><button class="btn" data-plan="ask">Ask again (new run, new id)</button><button class="btn ghost" data-plan="greedy" data-why="gpt-4.1 plan ${p.id} rejected twice; showing the greedy rule's plan">Show the greedy plan for ${t0}</button></div></div></div>`;
  const d = p && S.decisions[p.id];
  const exTag = p && p.example ? ` ${fixture(EXAMPLE)}` : "";
  const stamp = view === "approved" ? `<span class="stamp ok">approved</span><span class="stamp dry">dry run logged</span>${exTag}` : view === "rejected" ? `<span class="stamp no">rejected</span>${exTag}` : view === "preview" ? `<span class="stamp dry">preview</span> ${fixture("not a run, not approvable")}` : `<span class="stamp prop">proposed</span>${p.kind === "llm" ? ` ${fixture(EXAMPLE)}` : ""}`;
  const by = view === "preview" ? "layout preview with the Mistral Large 4 label; no Mistral run exists" : p.kind === "greedy" ? `<span class="chip warn">${icon("warn", 13)}${byLine(p)}</span>` : byLine(p);
  const header = `<header><h2>${view === "preview" ? "Plan preview" : `Plan ${p.id}`}</h2>${stamp}<span class="hint">${by}</span></header>`;
  let decision;
  if (view === "approved") decision = `<div class="call okc" style="margin-top:10px">${icon("check")}<div>Plan <b>${p.id}</b> approved by <b>${esc(d.who)}</b> at ${d.at}. Dry run: ${A.moves.length} moves, ${A.bikes} bikes written to vp.action_log. No truck received anything.</div></div>${whatIf(p, A, o, none, t0)}
    <div style="margin-top:10px"><button class="btn ghost sm" data-eval>Compare with greedy across 28 moments</button></div>`;
  else if (view === "rejected") decision = `<div class="call err" style="margin-top:10px">${icon("x")}<div>Plan <b>${p.id}</b> rejected by <b>${esc(d.who)}</b> at ${d.at}: “${esc(d.why)}”. Logged as <i>rejected</i>; no dry run, nothing sent.</div></div>
    <div style="display:flex;gap:10px;margin-top:10px;flex-wrap:wrap"><button class="btn sm" data-plan="ask">Ask for a new plan (new id)</button><button class="btn ghost sm" data-eval>Compare with greedy across 28 moments</button></div>`;
  else if (view === "preview") decision = `<div class="call warn" style="margin-top:10px">${icon("warn")}<div><b>No decision here.</b> This screen only checks how the Mistral label fits; the moves shown are OpenAI gpt-4.1's recorded Monday answer. Switch the model back to ask for a real plan.</div></div>`;
  else decision = `<div style="border-top:1px solid var(--rule);margin-top:10px;padding-top:10px"><div class="decide">
      <label class="field">Your name<input id="who" placeholder="e.g. Camille, dispatch" autocomplete="off"></label>
      <label class="field">Type exactly: approve ${p.id}<input id="phrase" placeholder="approve ${p.id}" autocomplete="off"></label>
      <button class="btn" id="approve" disabled>Approve dry run</button>
      <div class="row2"><label class="field" style="flex:1">Or reject, with a reason<input id="why" placeholder="e.g. truck 2 is at the depot" autocomplete="off"></label><button class="btn danger" id="reject" disabled>Reject</button></div></div>
      <p class="approx">Approve logs a dry run only: no truck receives it. Spaces at the ends of the phrase are ignored; case matters.</p></div>`;
  const pre = ["approved", "rejected"].includes(view) ? "" : truckSummary(A, t0) + quote(p, A);
  return `<div class="sheet">${header}<div class="body" style="padding-top:8px">${attemptsList(p, A, view)}${pre}${decision}</div></div>
    <div class="sheet"><header><h2>Truck routes</h2><span class="hint">${A.trucks.length} trucks · 15 km/h, roads 1.3 × straight line, 5 min a stop</span></header><div class="body" style="padding-top:6px">${["approved", "rejected"].includes(view) ? truckSummary(A, t0) + quote(p, A) : ""}${routes(A, t0)}
    <p class="approx">Arrive = start at the first donor plus route time. Due = when the station is forecast to run out; “not within 2 h” means no run-out is forecast before the 2 h horizon. From planner.assign_trucks.</p></div></div>`;
}

/* ========== (d) EVALUATION ========== */
function renderEval() {
  const bt = EV.backtest, al = bt.alert_budget.methods, ag = EV.agent, pr = ag.paired;
  const T = al.timestral, P = al.persistence, n = bt.origins * 30;
  const o = ORIGINS[S.evalCase], c = EV.per_origin_hits[S.evalCase], arms = AG[o];
  const cal = EV.calibration, b25 = cal.raw.bins.find(b => b.lo === 0.2);
  const lg = pr.llm_minus_greedy, zb = lg.zero_bike_min, nd = lg.no_dock_min, ci = c2 => `95% CI ${c2[0].toFixed(1)} to ${c2[1].toFixed(1)}`;
  $("#eval").innerHTML = `<div class="head"><div><p class="lead">${T.hits} of ${fmt(n)} Timestral alerts hit (${pct(T.precision)} vs ${pct(P.precision)} for “fewest bikes now”).</p>
    <p class="sub">Held-out week 28 Nov to 4 Dec 2026, after Timestral's release: 28 moments × 30 alerts, ${fmt(bt.stations)} stations, protocol frozen first (PROTOCOL.md, sha256 ${bt.protocol_sha256.slice(0, 8)}). One other held-out moment (1 Dec 08:00) ran once as a smoke test before the rules; nothing changed after it.</p></div></div>
  <div class="verdicts" id="verdicts">
    <div class="prov plain"><span class="pill">${icon("check", 14)}Forecast: pass line met</span><br>Precision above “fewest bikes now” <b>and</b> 60-minute error at most 0.9 of it. Gap +${Math.round((T.precision - P.precision) * 1000) / 10} points (95% CI ${EV.diff_ci95.map(v => (v * 100).toFixed(1)).join(" to ")}); error ratio ${bt.mae60_ratio_vs_persistence} (CI ${EV.ratio_ci95.map(v => v.toFixed(3)).join(" to ")}). Only Vide is scored.</div>
    <div class="prov plain" id="momentbox"><b>${olab(o)}</b>${S.evalFrom === "plan" ? " (from your plan's receipt)" : ""}<br>Timestral alerts hit <b>${c.hits.timestral} of 30</b> (fewest bikes ${c.hits.persistence}, random ${c.hits.random}); ${c.positives} ran out. No-bike station-minutes, network: ${fmt(arms.none.zero_bike_min)} no action · ${fmt(arms.greedy.zero_bike_min)} greedy · ${fmt(arms.llm.zero_bike_min)} gpt-4.1${arms.llm.status === "invalid" ? " (<b>invalid after retry</b>, counted as no moves)" : ""}. <a class="link" href="#ec" data-jump>Recorded case below</a></div>
    <div class="prov plain" id="agentverdict"><span class="pill warn">${icon("warn", 14)}Agent: mixed, worse on empty stations</span><br>Against greedy, gpt-4.1 (stand-in) was worse on no-bike minutes, <b>+${zb.mean_per_origin} station-minutes per moment</b> (${ci(zb.ci95)}), and better on no-free-dock minutes, <b>${nd.mean_per_origin}</b> (${ci(nd.ci95)}). ${ag.per_arm.llm.status.invalid} of 28 plans stayed invalid after one retry and counted as no moves.</div>
  </div>
  <div class="evalgrid">
    <div class="sheet"><header><h2>Alerts that really ran out within the hour</h2><span class="hint">hits of 840</span></header><div class="body">${precisionChart(al, EV.method_ci95, n)}
      <p class="cap">Whiskers: 95% interval, resampling the 28 moments 10,000 times. ${pct(T.recall)} of all ${fmt(bt.alert_budget.positives)} run-outs were caught: 30 alerts cannot cover every one.</p></div></div>
    <div class="sheet"><header><h2>Forecast error by time ahead</h2><span class="hint">mean absolute error, bikes</span></header><div class="body">${maeChart(bt.mae_by_horizon_min)}
      <p class="cap">At 60 minutes Timestral misses by ${bt.mae_by_horizon_min.timestral[3].toFixed(2)} bikes, “bikes stay the same” by ${bt.mae_by_horizon_min.persistence[3].toFixed(2)}.</p></div></div>
    <div class="sheet"><header><h2>Raw scores understated run-out risk</h2></header><div class="body">${calibChart(cal)}
      <p class="cap">Across all ${fmt(cal.rows)} held-out rows the raw score averaged ${rawMean(cal, "mean_pred")}, but ${rawMean(cal, "observed")} really ran out. When the raw score said ${pct(b25.mean_pred)}, ${pct(b25.observed)} ran out. An isotonic fit on the week before (21 to 28 Nov) brings the calibration error from ${cal.raw.ece.toFixed(4)} to ${cal.isotonic.ece.toFixed(4)} on this week. The likely range held the real count ${pct(bt.coverage_q10_q90)} of the time (aim 80%).</p></div></div>
    <div class="sheet wide"><header><h2>Does the agent help? Station-minutes with no bikes, whole network, 2 h after each moment</h2><span class="hint">paired over the 28 moments: mean per moment (95% CI)</span></header><div class="body">${armChart(pr)}
      <p class="cap">Lower is better. The LLM arm is <b>OpenAI gpt-4.1 standing in for Mistral Large 4</b>. It left stations empty ${pr.llm_minus_greedy.zero_bike_min.mean_per_origin} more station-minutes per moment than the greedy rule, but had ${-pr.llm_minus_greedy.no_dock_min.mean_per_origin} fewer no-dock minutes. ${ag.per_arm.llm.status.invalid} of 28 LLM plans were still invalid after one retry and count as no moves; the retry fixed ${ag.per_arm.llm.fixed_by_retry} of ${ag.per_arm.llm.retries} rejected first answers. Simulation: ${esc(ag.replay_caveat)}</p></div></div>
    <div class="sheet"><header><h2>Inspect one moment</h2></header><div class="body">
      <label class="field">Moment<select id="ec">${ORIGINS.map((x, i) => `<option value="${i}"${i === S.evalCase ? " selected" : ""}>${olab(x)}${AG[x].llm.status === "invalid" ? " · LLM invalid" : ""}</option>`).join("")}</select></label>
      <table style="margin-top:10px"><colgroup><col><col style="width:96px"></colgroup><tbody>
        <tr><td>Stations that ran out within the hour</td><td class="n">${c.positives}</td></tr>
        <tr><td><b>Timestral alerts that hit</b></td><td class="n"><b>${c.hits.timestral} / 30</b></td></tr>
        <tr><td>Fewest bikes now</td><td class="n">${c.hits.persistence} / 30</td></tr>
        <tr><td>Same time last week</td><td class="n">${c.hits.seasonal_week} / 30</td></tr>
        <tr><td>Random</td><td class="n">${c.hits.random} / 30</td></tr>
        <tr><td colspan="2" class="muted" style="font-size:.72rem;padding-top:12px">No-bike station-minutes, whole network</td></tr>
        <tr><td>No action</td><td class="n">${fmt(arms.none.zero_bike_min)}</td></tr>
        <tr><td>Greedy, ${arms.greedy.moves.length} moves</td><td class="n">${fmt(arms.greedy.zero_bike_min)}</td></tr>
        <tr><td>LLM stand-in, ${arms.llm.status === "invalid" ? `<span class="tag">invalid after retry</span>` : `${arms.llm.moves.length} moves${arms.llm.attempts > 1 ? ", after retry" : ""}`}</td><td class="n">${fmt(arms.llm.zero_bike_min)}</td></tr></tbody></table>
      <h3 style="margin:14px 0 4px;font-size:.86rem">Recorded gpt-4.1 case ${fixture("read-only")}</h3>
      <p class="approx" style="margin:0 0 4px">From the A2 evaluation (agent_eval.parquet). It cannot be approved; a plan to act on is a fresh run on the Plan tab.</p>
      <ul class="attempts" style="font-size:.8rem">${arms.llm.rejected.map((r, i) => `<li><span class="who">Attempt ${i + 1}</span><span>validator rejected: ${esc(r)}</span></li>`).join("")}${arms.llm.status === "proposed" ? `<li><span class="who">Attempt ${arms.llm.attempts}</span><span>passed: ${arms.llm.moves.length} moves, ${arms.llm.bikes} bikes</span></li>` : ""}</ul>
      ${arms.llm.rationale ? `<p class="clamp" style="font-size:.8rem;margin:6px 0" title="${esc(arms.llm.rationale)}">“${esc(arms.llm.rationale)}”</p>` : ""}
      <p class="cap">${traceLink(arms.llm, "LLM trace for this moment", true)}</p></div></div>
  </div>`;
  $("#ec").onchange = e => { S.evalCase = +e.target.value; S.evalFrom = ""; renderEval(); };
  $("#eval [data-jump]").onclick = e => { e.preventDefault(); $("#ec").scrollIntoView({ block: "center" }); };
}
function precisionChart(al, ci, n) {
  const rows = [["timestral", "Timestral"], ["persistence", "Fewest bikes now"], ["seasonal_week", "Same time last week"], ["random", "Random 30"]];
  const W = 420, rh = 40, L = 140, H = rows.length * rh + 24, x = v => L + (W - L - 74) * v / .7;
  let s = [0, .2, .4, .6].map(v => `<line x1="${x(v)}" x2="${x(v)}" y1="0" y2="${H - 22}" stroke="#eceef2"/><text x="${x(v)}" y="${H - 6}" text-anchor="middle" font-size="11" fill="#5f6673">${v * 100}%</text>`).join("");
  rows.forEach(([k, lab], i) => {
    const y0 = i * rh + 8, v = al[k].precision, c = ci[k], hot = k === "timestral", ym = y0 + 12;
    s += `<text x="${L - 10}" y="${y0 + 16}" text-anchor="end" font-size="13" font-weight="${hot ? 700 : 500}" fill="var(--ink)">${lab}</text>`;
    s += `<rect x="${x(0)}" y="${y0 + 3}" width="${x(v) - x(0)}" height="18" rx="3" fill="${hot ? "#5b6170" : "#c3c8d1"}"/>`;
    s += `<line x1="${x(c[0])}" x2="${x(c[1])}" y1="${ym}" y2="${ym}" stroke="var(--ink)" stroke-width="1.6"/><line x1="${x(c[0])}" x2="${x(c[0])}" y1="${ym - 6}" y2="${ym + 6}" stroke="var(--ink)" stroke-width="1.6"/><line x1="${x(c[1])}" x2="${x(c[1])}" y1="${ym - 6}" y2="${ym + 6}" stroke="var(--ink)" stroke-width="1.6"/>`;
    s += `<text x="${x(c[1]) + 7}" y="${y0 + 16}" font-size="12.5" font-weight="${hot ? 700 : 600}" fill="var(--ink)">${al[k].hits} · ${pct(v)}</text>`;
  });
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Hits of 840 alerts by method">${s}</svg>`;
}
function maeChart(m) {
  const W = 440, H = 214, L = 30, Rr = 18, T = 12, B = 26, x = i => L + (W - L - Rr) * i / 7, y = v => T + (H - T - B) * (1 - v / 6);
  let s = [0, 2, 4, 6].map(v => `<line x1="${L}" x2="${W - Rr}" y1="${y(v)}" y2="${y(v)}" stroke="#eceef2"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="#5f6673">${v}</text>`).join("");
  [0, 3, 7].forEach(i => s += `<text x="${x(i)}" y="${H - 7}" text-anchor="${i === 7 ? "end" : "middle"}" font-size="11" fill="#5f6673">${m.minutes[i]} min</text>`);
  const ser = [["seasonal_week", "Same time last week", "#7d8491", "2 4"], ["persistence", "Bikes stay the same", "#5f6673", "6 4"], ["timestral", "Timestral", "var(--ink)", ""]];
  ser.forEach(([k, lab, col, dash]) => { const v = m[k]; s += `<polyline points="${v.map((a, i) => `${x(i)},${y(a)}`).join(" ")}" fill="none" stroke="${col}" stroke-width="${dash ? 1.8 : 2.6}"${dash ? ` stroke-dasharray="${dash}"` : ""} stroke-linejoin="round"/>`; });
  s += `<text x="${x(7)}" y="${y(m.seasonal_week[7]) - 8}" text-anchor="end" font-size="11.5" fill="var(--ink-2)">Same time last week</text>`;
  s += `<text x="${x(7)}" y="${y(m.persistence[7]) - 8}" text-anchor="end" font-size="11.5" fill="var(--ink-2)">Bikes stay the same</text>`;
  s += `<text x="${x(7)}" y="${y(m.timestral[7]) + 18}" text-anchor="end" font-size="11.5" font-weight="700" fill="var(--ink)">Timestral</text>`;
  s += `<line x1="${x(3)}" x2="${x(3)}" y1="${y(m.persistence[3]) - 4}" y2="${y(m.timestral[3]) + 4}" stroke="var(--ink)" stroke-width="1"/><circle cx="${x(3)}" cy="${y(m.timestral[3])}" r="4" fill="var(--ink)"/><circle cx="${x(3)}" cy="${y(m.persistence[3])}" r="4" fill="#fff" stroke="#5f6673" stroke-width="2"/>`;
  s += `<text x="${x(3) - 8}" y="${y(m.persistence[3]) - 12}" text-anchor="middle" font-size="12" font-weight="700" fill="var(--ink)">60 min: ${m.timestral[3].toFixed(2)} vs ${m.persistence[3].toFixed(2)} bikes</text>`;
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Mean absolute error by horizon">${s}</svg>`;
}
function rawMean(cal, k) { const bs = cal.raw.bins, n = bs.reduce((a, b) => a + b.n, 0); return `${(bs.reduce((a, b) => a + b.n * b[k], 0) / n * 100).toFixed(1)}%`; }
function calibChart(cal) {
  const W = 420, H = 236, L = 44, B = 40, T = 12, Rr = 16, x = v => L + (W - L - Rr) * v, y = v => T + (H - T - B) * (1 - v);
  let s = [0, .5, 1].map(v => `<line x1="${L}" x2="${W - Rr}" y1="${y(v)}" y2="${y(v)}" stroke="#eceef2"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="#5f6673">${v * 100}%</text><text x="${x(v)}" y="${H - 24}" text-anchor="${v === 1 ? "end" : "middle"}" font-size="11" fill="#5f6673">${v * 100}%</text>`).join("");
  s += `<text x="${(L + W - Rr) / 2}" y="${H - 6}" text-anchor="middle" font-size="11.5" font-weight="600" fill="var(--ink-2)">Peak 15-min score (raw) or calibrated probability</text><text x="12" y="${(T + H - B) / 2}" text-anchor="middle" font-size="11.5" font-weight="600" fill="var(--ink-2)" transform="rotate(-90 12 ${(T + H - B) / 2})">Observed run-out within the hour</text>`;
  s += `<line x1="${x(0)}" y1="${y(0)}" x2="${x(1)}" y2="${y(1)}" stroke="#9aa1ad" stroke-width="1.2" stroke-dasharray="4 3"/>`;
  const pts = (bins, col, fill) => bins.filter(b => b.n >= 30).map(b => `<circle cx="${x(b.mean_pred)}" cy="${y(b.observed)}" r="5" fill="${fill}" stroke="${col}" stroke-width="2"><title>Forecast ${pct(b.mean_pred)}, observed ${pct(b.observed)}, ${fmt(b.n)} cases</title></circle>`).join("");
  const line = (bins, col, dash) => `<polyline points="${bins.filter(b => b.n >= 30).map(b => `${x(b.mean_pred)},${y(b.observed)}`).join(" ")}" fill="none" stroke="${col}" stroke-width="1.5"${dash ? ` stroke-dasharray="${dash}"` : ""}/>`;
  s += line(cal.isotonic.bins, "#5f6673", "") + pts(cal.isotonic.bins, "#5f6673", "#fff") + line(cal.raw.bins, "var(--vide)", "") + pts(cal.raw.bins, "var(--vide)", "var(--vide)");
  const b = cal.raw.bins.find(z => z.lo === 0.2);
  s += `<line x1="${x(b.mean_pred) - 3}" y1="${y(b.observed) - 4}" x2="${x(.12)}" y2="${y(.74)}" stroke="var(--vide)"/><text x="${x(.02)}" y="${y(.78)}" font-size="11.5" font-weight="700" fill="var(--vide)">said ${pct(b.mean_pred)}, ${pct(b.observed)} ran out</text>`;
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Calibration, raw and isotonic">${s}</svg><div class="legend" style="padding:0"><span><i class="dot v"></i>Raw score</span><span><i class="dot" style="border:2px solid #5f6673"></i>After isotonic fit</span><span class="muted">bins with 30+ cases; ${fmt(cal.rows)} held-out rows</span></div>`;
}
function armChart(pr) {
  const rows = [["Greedy minus no action", pr.greedy_minus_none], ["LLM stand-in minus no action", pr.llm_minus_none], ["LLM stand-in minus greedy", pr.llm_minus_greedy]];
  const panel = (key, title, x0, w, lo, hi, ticks) => {
    const x = v => x0 + w * (v - lo) / (hi - lo);
    let s = `<text x="${x0}" y="12" font-size="12" font-weight="700" fill="var(--ink)">${title}</text>`;
    s += ticks.map(v => `<line x1="${x(v)}" x2="${x(v)}" y1="22" y2="${22 + rows.length * 42}" stroke="${v === 0 ? "var(--ink-2)" : "#eceef2"}"/><text x="${x(v)}" y="${22 + rows.length * 42 + 14}" text-anchor="middle" font-size="11" fill="#5f6673">${v > 0 ? "+" : ""}${v}</text>`).join("");
    rows.forEach(([, d], i) => {
      const r = d[key], yy = 22 + i * 42 + 25, c = r.ci95, sg = v => `${v > 0 ? "+" : ""}${v.toFixed(1)}`, half = 66;
      s += `<line x1="${x(c[0])}" x2="${x(c[1])}" y1="${yy}" y2="${yy}" stroke="var(--ink)" stroke-width="1.6"/><line x1="${x(c[0])}" x2="${x(c[0])}" y1="${yy - 6}" y2="${yy + 6}" stroke="var(--ink)" stroke-width="1.6"/><line x1="${x(c[1])}" x2="${x(c[1])}" y1="${yy - 6}" y2="${yy + 6}" stroke="var(--ink)" stroke-width="1.6"/>`;
      s += `<circle cx="${x(r.mean_per_origin)}" cy="${yy}" r="5.5" fill="var(--ink)" stroke="#fff" stroke-width="1.5"/><text x="${Math.min(Math.max(x(r.mean_per_origin), x0 + half), x0 + w - half)}" text-anchor="middle" y="${yy - 10}" font-size="11.5" fill="var(--ink)"><tspan font-weight="700">${sg(r.mean_per_origin)}</tspan> (${sg(c[0])} to ${sg(c[1])})</text>`;
    });
    return s;
  };
  const W = 900, L = 210, H = 22 + rows.length * 42 + 22;
  let s = rows.map(([lab], i) => `<text x="${L - 14}" y="${22 + i * 42 + 29}" text-anchor="end" font-size="13" font-weight="600" fill="var(--ink)">${lab}</text>`).join("");
  s += panel("zero_bike_min", "No bikes (min per moment)", L + 10, 330, -360, 100, [-300, -200, -100, 0, 100]);
  s += panel("no_dock_min", "No free dock (min per moment)", L + 400, 250, -60, 25, [-50, -25, 0, 25]);
  const tot = EV.agent.per_arm;
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Paired differences between arms">${s}</svg>
    <table style="margin-top:6px;font-size:.8rem"><thead><tr><th>Totals over 28 moments</th><th class="n">no bikes</th><th class="n">no free dock</th><th class="n">donors emptied</th><th class="n">moves</th></tr></thead><tbody>
    ${["none", "greedy", "llm"].map(a => `<tr><td>${{ none: "No action", greedy: "Greedy rule (code only)", llm: "LLM: OpenAI gpt-4.1 stand-in" }[a]}</td><td class="n">${fmt(tot[a].zero_bike_min)}</td><td class="n">${fmt(tot[a].no_dock_min)}</td><td class="n">${fmt(tot[a].donor_emptied_min)}</td><td class="n">${tot[a].moves}</td></tr>`).join("")}</tbody></table>`;
}

/* ========== (e) ACTION LOG ========== */
/* Only real session events: proposals from Ask (or the greedy fallback) and Approve/Reject clicks. */
function logRows() {
  const rows = [];
  for (const p of S.proposals) {
    const A = p.A;
    if (p.status === "invalid") rows.push([p.origin, `${p.at}:20`, p.id, "invalid", "guardrail", `2 attempts: ${A.rejected.join("; then ")}`, p, p.example]);
    else rows.push([p.origin, `${p.at}:20`, p.id, "proposed", p.kind === "greedy" ? "greedy rule" : `agent:${p.model}`, `${A.moves.length} moves, ${A.bikes} bikes${p.kind === "greedy" ? `, no model${p.why ? ` (${p.why.split(";")[0]})` : ""}` : A.attempts > 1 ? `, after 1 retry (${A.rejected[0]})` : ""}`, p, p.example]);
    const d = S.decisions[p.id];
    if (!d) continue;
    if (d.event === "approved") {
      rows.push([p.origin, `${d.at}:40`, p.id, "approved", `human:${d.who}`, `typed “approve ${p.id}”`, null, p.example]);
      rows.push([p.origin, `${d.at}:41`, p.id, "executed_dry_run", "system", `${A.moves.length} moves, ${A.bikes} bikes recorded, no truck sent`, null, p.example]);
    } else rows.push([p.origin, `${d.at}:40`, p.id, "rejected", `human:${d.who}`, `reason: “${d.why}”`, null, p.example]);
  }
  return rows.sort((a, b) => (a[0] + a[1]) < (b[0] + b[1]) ? -1 : 1);
}
const STAMP = { proposed: ["prop", "proposed"], invalid: ["inv", "invalid"], approved: ["ok", "approved"], rejected: ["no", "rejected"], executed_dry_run: ["dry", "dry run"] };
function renderLog() {
  const all = logRows(), rows = all.filter(r => S.logFilter === "all" || r[3] === S.logFilter);
  const trace = p => !p ? `<span class="muted">no model call</span>` : p.kind === "greedy" ? `<span class="muted">no model, no trace</span>` : traceLink(p.A, "Langfuse", p.traced, p.traceUrl);
  $("#log").innerHTML = `<div class="head"><div><p class="lead">${all.length} events, ${all.filter(r => r[3] === "executed_dry_run").length} dry run, <span class="v">0</span> real truck moves.</p>
    <p class="sub">Every proposal, check, decision and dry run, in order, from the ClickHouse table vp.action_log (Store.events()). Every row names the proposal id it belongs to. Nothing is deleted: a rejected plan stays, stamped. Recorded evaluation answers are not here; they live in Evaluation.</p></div></div>
    <div class="sheet"><header><h2>Events</h2><span role="group" aria-label="Filter events" style="margin-left:auto;display:inline-flex;gap:6px;flex-wrap:wrap">${["all", "proposed", "invalid", "approved", "rejected", "executed_dry_run"].map(f => `<button class="btn ghost sm" data-f="${f}" aria-pressed="${S.logFilter === f}">${f === "all" ? "All" : STAMP[f][1]}</button>`).join("")}</span></header>
    <div class="body"><table id="logtable"><colgroup><col style="width:178px"><col style="width:86px"><col style="width:110px"><col style="width:170px"><col><col style="width:190px"></colgroup><thead><tr><th>Moment, time</th><th>Plan</th><th>Event</th><th>Actor</th><th>Detail</th><th>Trace</th></tr></thead><tbody>${rows.map(r => `<tr data-pid="${r[2]}" data-ev="${r[3]}"><td class="n" style="text-align:left">${olab(r[0]).replace(/, \d\d:\d\d$/, "")}, ${r[1]}</td><td><code>${r[2]}</code></td><td><span class="stamp ${STAMP[r[3]][0]}">${STAMP[r[3]][1]}</span></td><td>${esc(r[4])}${r[7] ? ` ${fixture("example")}` : ""}</td><td>${esc(r[5])}</td><td>${r[3] === "proposed" || r[3] === "invalid" ? trace(r[6]) : `<span class="muted">no model call</span>`}</td></tr>`).join("") || `<tr><td colspan="6" class="muted" style="padding:20px">${all.length ? `No ${STAMP[S.logFilter][1]} events yet.` : "No events yet. Rows appear when a plan is proposed on the Plan tab and when someone approves or rejects it."}</td></tr>`}</tbody></table>
    <p class="approx">Plan ids and clock times are wireframe samples; the app reads them from vp.action_log. Rows tagged “example” belong to an example of a fresh run (recorded answer); a recorded trace is linked once, later examples say the link appears after a real run.</p></div></div>`;
  $("#log").querySelectorAll("[data-f]").forEach(b => b.onclick = () => { S.logFilter = b.dataset.f; renderLog(); });
}

/* ---------- render ---------- */
function render() {
  chips(); wf();
  ({ live: renderLive, replay: renderReplay, plan: renderPlan, eval: renderEval, log: renderLog })[S.tab]();
}
const start = (location.hash || "#/replay").replace(/^#\/?/, "");
go(["live", "replay", "plan", "eval", "log"].includes(start) ? start : "replay");
