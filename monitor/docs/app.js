// Stock Valuation Monitor UI — reads JSON written by the GitHub Actions engine.
const OWNER = location.hostname.endsWith("github.io") ? location.hostname.split(".")[0] : "unnamedstreakbreaker";
const REPO = location.hostname.endsWith("github.io") ? (location.pathname.split("/")[1] || "stock-valuation-agent") : "stock-valuation-agent";
const GH = `https://github.com/${OWNER}/${REPO}`;
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let INDEX = { companies: [] };
const CUR = { INR: "₹", USD: "$", EUR: "€", GBP: "£", JPY: "¥" };

const n = (x, d = 2) => x == null ? "—" : Number(x).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
const money = (x, c) => x == null ? "—" : (CUR[c] || (c ? c + " " : "")) + n(x);
const pct = (x, sign = true) => x == null ? "—" : `<span class="${x >= 0 ? "up" : "down"}">${sign && x >= 0 ? "+" : ""}${(x * 100).toFixed(1)}%</span>`;
const pctPlain = (x) => x == null ? "—" : (x * 100).toFixed(1) + "%";
const big = (x, c) => {
  if (x == null) return "—";
  const s = CUR[c] || "";
  if (c === "INR") return s + n(x / 1e7, 0) + " cr";
  const a = Math.abs(x);
  return s + (a >= 1e12 ? n(x / 1e12) + "T" : a >= 1e9 ? n(x / 1e9) + "B" : a >= 1e6 ? n(x / 1e6) + "M" : n(x, 0));
};
const pill = (t) => t ? `<span class="pill ${esc(String(t).split(" ")[0])}">${esc(t)}</span>` : "—";
const when = (iso) => iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—";

async function getJSON(path) {
  const r = await fetch(path + "?t=" + Date.now());
  if (!r.ok) throw new Error(path + " " + r.status);
  return r.json();
}

async function loadIndex() {
  try { INDEX = await getJSON("data/index.json"); } catch { INDEX = { companies: [] }; }
  $("#updated").textContent = INDEX.updated ? "Last refresh " + when(INDEX.updated) : "Waiting for first refresh";
  renderRank();
}

function renderRank() {
  const rows = INDEX.companies || [];
  if (!rows.length) { $("#rank").innerHTML = `<tr><td class="l muted">No companies yet. The first run is populating data; check back in a couple of minutes.</td></tr>`; return; }
  $("#rank").innerHTML = `<tr><th>#</th><th class="l">Company</th><th>Current</th><th>Base price</th><th>Bear</th><th>Base</th><th>Bull</th><th>Base upside</th><th class="l">Valuation</th><th class="l">Outlook (score)</th><th class="l">Confidence</th></tr>` +
    rows.map((r, i) => `<tr class="click" data-s="${esc(r.symbol)}"><td>${i + 1}</td><td class="l"><b>${esc(r.name)}</b><br><span class="muted small">${esc(r.symbol)} · ${esc(r.exchange || "")}</span></td>
      <td>${money(r.current, r.currency)}</td><td>${money(r.fair, r.currency)}</td><td>${money(r.targets?.bear, r.currency)}</td>
      <td>${money(r.targets?.base, r.currency)}</td><td>${money(r.targets?.bull, r.currency)}</td><td>${pct(r.upside_base)}</td>
      <td class="l">${pill(r.verdict)}</td><td class="l">${pill(r.outlook)} ${r.score ?? ""}</td><td class="l">${pill(r.confidence)}</td></tr>`).join("");
  document.querySelectorAll("#rank tr.click").forEach((tr) => tr.onclick = () => location.hash = tr.dataset.s);
}

// ---- search / validate ----
function norm(s) { return String(s || "").toLowerCase().replace(/\b(ltd|limited|inc|corp|corporation|plc|co)\b\.?/g, "").replace(/[^a-z0-9]/g, ""); }
function findLocal(q) {
  const k = norm(q); if (!k) return null;
  return (INDEX.companies || []).find((c) => norm(c.symbol) === k || norm(c.symbol.split(".")[0]) === k || norm(c.name) === k)
      || (INDEX.companies || []).find((c) => norm(c.name).includes(k) && k.length >= 3);
}
$("#searchForm").onsubmit = (e) => {
  e.preventDefault();
  const q = $("#q").value.trim(); if (!q) return;
  const hit = findLocal(q);
  if (hit) { $("#searchResult").innerHTML = ""; location.hash = hit.symbol; return; }
  const title = encodeURIComponent("add: " + q);
  const body = encodeURIComponent("Validate this company on Yahoo Finance, value it and add it to monitoring.\n\npeers: \n\n(Optional: put peer tickers after `peers:`, comma separated, e.g. TCS.NS, WIPRO.NS)");
  $("#searchResult").innerHTML = `<div class="card"><b>${esc(q)}</b> isn't on the watchlist yet.
    <p class="muted">Adding it runs the validator: the name is checked against Yahoo Finance listings (NSE preferred for Indian companies). If it's a real listed company, the valuation is computed and it joins hourly monitoring. Takes about 1–2 minutes.</p>
    <a class="btn" target="_blank" rel="noopener" href="${GH}/issues/new?title=${title}&body=${body}">Validate &amp; add →</a>
    <a class="btn ghost" target="_blank" rel="noopener" href="${GH}/actions/workflows/monitor.yml">or run it from Actions</a>
    <p class="muted small">You'll submit a GitHub issue titled “add: ${esc(q)}”. The bot replies with the result (or says the company isn't valid) and closes it. Only issues from the repo owner are processed.</p></div>`;
  pollFor(q);
};
let pollTimer;
function pollFor(q) {
  clearInterval(pollTimer);
  let tries = 0;
  pollTimer = setInterval(async () => {
    if (++tries > 40) return clearInterval(pollTimer);
    await loadIndex();
    const hit = findLocal(q);
    if (hit) { clearInterval(pollTimer); $("#searchResult").innerHTML = `<div class="card">✅ <b>${esc(hit.name)}</b> validated and added. <a href="#${esc(hit.symbol)}">Open →</a></div>`; }
  }, 15000);
}

// ---- detail ----
function chart(r) {
  const pts = r.chart || []; if (pts.length < 2) return "<p class='muted'>No price history.</p>";
  const c = r.currency, v = r.valuation, t = v.targets || {}, f = r.first_prediction || {};
  const W = 900, H = 300, L = 60, R = 120, T = 14, B = 26;
  const prices = pts.map((p) => p[1]);
  const lines = [["fair", v.fair_value, "var(--fair)", "Fair"], ["bear", t.bear, "var(--bear)", "Bear 12m"], ["base", t.base, "var(--base)", "Base 12m"], ["bull", t.bull, "var(--bull)", "Bull 12m"]].filter((l) => l[1]);
  const all = prices.concat(lines.map((l) => l[1]));
  let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
  const x = (i) => L + (i / (pts.length - 1)) * (W - L - R), y = (p) => T + (1 - (p - lo) / (hi - lo)) * (H - T - B);
  const path = pts.map((p, i) => (i ? "L" : "M") + x(i).toFixed(1) + " " + y(p[1]).toFixed(1)).join(" ");
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((k) => lo + k * (hi - lo));
  const fi = f.date ? pts.findIndex((p) => p[0] >= f.date) : -1;
  // simple label de-overlap
  const lab = lines.map((l) => ({ l, yy: y(l[1]) })).sort((a, b) => a.yy - b.yy);
  for (let i = 1; i < lab.length; i++) if (lab[i].yy - lab[i - 1].yy < 14) lab[i].yy = lab[i - 1].yy + 14;
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="1 year price with targets">
    ${ticks.map((tk) => `<line x1="${L}" x2="${W - R}" y1="${y(tk)}" y2="${y(tk)}" stroke="var(--line)"/><text x="${L - 8}" y="${y(tk) + 4}" text-anchor="end" font-size="11" fill="var(--muted)">${n(tk, 0)}</text>`).join("")}
    <text x="${L}" y="${H - 6}" font-size="11" fill="var(--muted)">${pts[0][0]}</text><text x="${W - R}" y="${H - 6}" font-size="11" fill="var(--muted)" text-anchor="end">${pts[pts.length - 1][0]}</text>
    ${lab.map(({ l, yy }) => `<line x1="${L}" x2="${W - R}" y1="${y(l[1])}" y2="${y(l[1])}" stroke="${l[2]}" stroke-dasharray="5 4" stroke-width="1.5"/><text x="${W - R + 6}" y="${yy + 4}" font-size="11" fill="${l[2]}">${l[3]} ${n(l[1], 0)}</text>`).join("")}
    <path d="${path}" fill="none" stroke="var(--ink)" stroke-width="1.8"/>
    ${fi >= 0 ? `<circle cx="${x(fi)}" cy="${y(pts[fi][1])}" r="4.5" fill="var(--accent)"/><text x="${x(fi)}" y="${y(pts[fi][1]) - 9}" font-size="11" text-anchor="middle" fill="var(--accent)">monitoring start</text>` : ""}
  </svg>`;
}

async function showDetail(sym) {
  $("#listView").hidden = true; const el = $("#detailView"); el.hidden = false;
  el.innerHTML = "<p class='muted'>Loading…</p>";
  let r;
  try { r = await getJSON("data/" + sym.replace("^", "_") + ".json"); }
  catch { el.innerHTML = `<a class="back" href="#">← Watchlist</a><div class="notice">No data for ${esc(sym)} yet.</div>`; return; }
  const c = r.currency, v = r.valuation, t = v.targets || {}, a = r.analyst || {}, s = r.score, q = r.ratios || {}, tr = r.tracking || {}, f = r.first_prediction || {};
  const methodName = { pe: "P/E", ev_ebitda: "EV/EBITDA", dcf: "DCF", pb: "P/B" };
  el.innerHTML = `<a class="back" href="#">← Watchlist</a>
  <div class="hero"><div><h1>${esc(r.name)}</h1><div class="muted">${esc(r.symbol)} · ${esc(r.exchange || "")} · ${esc(r.sector || "")}${r.industry ? " / " + esc(r.industry) : ""}</div></div>
    <div style="text-align:right"><div class="price">${money(r.price.current, c)}</div><div class="muted small">Quote ${when(r.quote_time)} · refreshed ${when(r.updated)}</div></div></div>
  <div style="margin-top:10px">${pill(v.verdict)} ${pill(s.outlook)} <span class="muted small">score ${s.score}/100 · confidence</span> ${pill(r.confidence)}</div>

  <div class="kpis">
    <div class="kpi fair"><div class="k">Base (fair) price</div><div class="v">${money(v.fair_value, c)}</div>${pct(v.upside.fair)}</div>
    <div class="kpi bear"><div class="k">12m bear</div><div class="v">${money(t.bear, c)}</div>${pct(v.upside.bear)}</div>
    <div class="kpi base"><div class="k">12m base</div><div class="v">${money(t.base, c)}</div>${pct(v.upside.base)}</div>
    <div class="kpi bull"><div class="k">12m bull</div><div class="v">${money(t.bull, c)}</div>${pct(v.upside.bull)}</div>
    <div class="kpi"><div class="k">Analyst consensus</div><div class="v">${money(a.mean, c)}</div><span class="muted small">${a.low ? money(a.low, c) + " – " + money(a.high, c) : "n/a"}${a.count ? " · " + a.count + " analysts" : ""}</span></div>
  </div>

  <h3>Price, 1 year, with model targets</h3>
  <div class="card chart">${chart(r)}<div class="legend"><span><i style="background:var(--ink)"></i>Close</span><span><i style="background:var(--fair)"></i>Fair value</span><span><i style="background:var(--bear)"></i>Bear</span><span><i style="background:var(--base)"></i>Base</span><span><i style="background:var(--bull)"></i>Bull</span></div></div>

  <h3>Monitoring</h3>
  <div class="cols">
    <div class="card"><b>Prediction vs reality</b>
      <table class="grid" style="margin-top:8px"><tr><th class="l"></th><th>At start (${esc(f.date || "—")})</th><th>Now</th></tr>
      <tr><td class="l">Price</td><td>${money(f.price, c)}</td><td>${money(r.price.current, c)}</td></tr>
      <tr><td class="l">Fair value</td><td>${money(f.fair, c)}</td><td>${money(v.fair_value, c)}</td></tr>
      <tr><td class="l">12m base target</td><td>${money(f.base, c)}</td><td>${money(t.base, c)}</td></tr>
      <tr><td class="l">Verdict</td><td>${esc(f.verdict || "—")}</td><td>${esc(v.verdict || "—")}</td></tr></table>
      <p class="small">Change since monitoring began: ${pct(tr.change_since_start)}. Progress toward the original base target: <b>${tr.progress_to_base_target == null ? "—" : (tr.progress_to_base_target * 100).toFixed(0) + "%"}</b>.</p></div>
    <div class="card"><b>Alerts</b>${(r.alerts || []).slice().reverse().slice(0, 12).map((x) => `<div class="alert"><b>${esc(x.type)}</b>${esc(x.message)} <span class="muted small">${when(x.time)}</span></div>`).join("") || "<p class='muted'>None yet.</p>"}</div>
  </div>

  <h3>How the base price was calculated</h3>
  <div class="card"><table class="grid"><tr><th class="l">Method</th><th>Value / share</th><th>Weight</th><th class="l">Inputs</th></tr>
    ${Object.entries(v.methods).map(([k, m]) => `<tr><td class="l">${methodName[k] || k}${v.used.includes(k) ? "" : " <span class='muted small'>(dropped)</span>"}</td><td>${money(m.value, c)}</td><td>${m.weight ? (m.weight * 100).toFixed(0) + "%" : "—"}</td><td class="l small">${esc(m.detail)}</td></tr>`).join("") || "<tr><td class='l'>No method had enough data.</td></tr>"}
  </table>
  <p class="small">Growth used: <b>${pctPlain(v.growth)}</b> (${esc(v.growth_source)}). Cost of equity ${pctPlain(v.cost_of_equity)}, terminal growth ${pctPlain(v.terminal_growth)}. 12m targets = fair × (1+g scenario) × multiple (bear 0.80, base 1.00, bull 1.15).</p>
  ${v.notes.length ? `<ul class="clean small">${v.notes.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}</div>

  <div class="cols">
   <div><h3>Quarterly results</h3><div class="tablewrap"><table class="grid"><tr><th class="l">Quarter</th><th>Revenue</th><th>EBITDA</th><th>Net profit</th><th>EPS</th></tr>
    ${(r.quarters || []).map((x) => `<tr><td class="l">${esc(x.period)}</td><td>${big(x.revenue, c)}</td><td>${big(x.ebitda, c)}</td><td>${big(x.net_profit, c)}</td><td>${n(x.eps)}</td></tr>`).join("") || "<tr><td class='l muted'>Not available</td></tr>"}</table></div></div>
   <div><h3>Key ratios</h3><table class="grid">
    ${[["TTM EPS", n(q.eps_ttm)], ["P/E (TTM)", n(q.pe_ttm, 1)], ["5y median P/E", n(q.pe_5y_median, 1)], ["P/B", n(q.pb, 2)], ["EV/EBITDA", n(q.ev_ebitda, 1)],
       ["ROE", pctPlain(q.roe)], ["ROCE (approx.)", pctPlain(q.roce)], ["Operating margin", pctPlain(q.operating_margin)], ["Debt / equity", n(q.debt_to_equity)],
       ["OCF / net profit", n(q.ocf_to_net_profit)], ["FCF (TTM)", big(q.fcf_ttm, c)], ["Net debt", big(q.net_debt, c)], ["Market cap", big(r.price.market_cap, c)],
       ["3y revenue CAGR", pctPlain(q.revenue_cagr_3y)], ["3y profit CAGR", pctPlain(q.profit_cagr_3y)], ["Promoter / insider", pctPlain(q.insider_pct)], ["Institutions", pctPlain(q.institution_pct)],
       ["52w range", money(r.price.low_52w, c) + " – " + money(r.price.high_52w, c)], ["200-DMA", money(r.price.dma_200, c)],
       ["1y return vs " + esc(r.benchmark), pctPlain(q.return_1y) + " vs " + pctPlain(q.bench_return_1y)], ["3y return vs " + esc(r.benchmark), pctPlain(q.return_3y) + " vs " + pctPlain(q.bench_return_3y)]]
       .map(([k, x]) => `<tr><td class="l">${k}</td><td>${x}</td></tr>`).join("")}</table></div>
  </div>

  ${(r.peers || []).length ? `<h3>Peers</h3><table class="grid"><tr><th class="l">Peer</th><th>P/E</th><th>EV/EBITDA</th><th>P/B</th></tr>${r.peers.map((p) => `<tr><td class="l">${esc(p.name || p.symbol)} <span class="muted small">${esc(p.symbol)}</span></td><td>${n(p.pe, 1)}</td><td>${n(p.ev_ebitda, 1)}</td><td>${n(p.pb, 2)}</td></tr>`).join("")}</table>` : ""}

  <div class="cols">
    <div><h3>Positives</h3><div class="card"><ul class="clean">${r.positives.map((x) => `<li>${esc(x)}</li>`).join("") || "<li class='muted'>None flagged</li>"}</ul></div></div>
    <div><h3>Risks & red flags</h3><div class="card"><ul class="clean">${s.red_flags.map((x) => `<li class="down"><b>${esc(x)}</b></li>`).join("")}${r.risks.map((x) => `<li>${esc(x)}</li>`).join("") || (s.red_flags.length ? "" : "<li class='muted'>None flagged</li>")}</ul></div></div>
  </div>

  <h3>Market conditions & news</h3>
  <div class="card">${r.market ? `<p>${esc(r.market)}</p>` : ""}${(r.news || []).map((x) => `<div class="alert">${pill(x.tag)} <a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a> <span class="muted small">${esc(x.source || "")} ${x.date ? "· " + when(x.date) : ""}</span></div>`).join("") || "<p class='muted'>No recent news.</p>"}
  <p class="muted small">News tags are keyword-based, not a reading of the article.</p></div>

  <div class="cols">
    <div><h3>Score breakdown</h3><table class="grid">${Object.entries(s.parts).map(([k, x]) => `<tr><td class="l">${k.replace("_", " ")}</td><td>${x}</td></tr>`).join("")}<tr><td class="l">red-flag penalty</td><td>-${Math.min(15, 5 * s.red_flags.length)}</td></tr><tr><td class="l"><b>Total</b></td><td><b>${s.score}</b></td></tr></table></div>
    <div><h3>Data gaps</h3><div class="card"><ul class="clean small">${r.data_gaps.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div></div>
  </div>
  <p class="muted small" style="margin-top:20px">Source: ${esc(r.data_source)}. Add peers by opening an issue titled “add: ${esc(r.symbol)}” with “peers: A, B” in the body. Remove with an issue titled “remove: ${esc(r.symbol)}”. Research output based on stated assumptions, not investment advice.</p>`;
  window.scrollTo(0, 0);
}

function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (h) showDetail(h); else { $("#detailView").hidden = true; $("#listView").hidden = false; }
}
window.addEventListener("hashchange", route);
loadIndex().then(route);
setInterval(loadIndex, 5 * 60 * 1000);
