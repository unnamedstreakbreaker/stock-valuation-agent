// NSE Software Stocks – 5-day forecast dashboard. Reads JSON built by engine/build.py.
{
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (x, d = 2) => x == null || isNaN(x) ? "—" : Number(x).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const rs = (x, d = 2) => x == null ? "—" : "₹" + num(x, d);
const cr = (x) => x == null ? "—" : "₹" + num(x / 1e7, 0) + " cr";
const pc = (x, d = 1) => x == null ? "—" : `<span class="${x >= 0 ? "up" : "down"} nowrap">${x >= 0 ? "+" : ""}${(x * 100).toFixed(d)}%</span>`;
const pp = (x, d = 1) => x == null ? "—" : (x * 100).toFixed(d) + "%";
const dt = (s) => s ? new Date(s.length === 10 ? s + "T00:00:00" : s).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—";
const dts = (s) => new Date(s + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
const when = (s) => s ? new Date(s).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—";
const tag = (t, text) => t ? `<span class="tag ${esc(String(t).split(" ")[0])}">${esc(text || t)}</span>` : "—";
const get = async (p) => { const r = await fetch(p + "?t=" + Date.now()); if (!r.ok) throw new Error(r.status); return r.json(); };

let INDEX = { companies: [] }, CUR = null, observers = [];

async function loadIndex() {
  try { INDEX = await get("data/index.json"); } catch { INDEX = { companies: [] }; }
  const ld = $("#ovLoad"); if (ld) ld.remove();
  $("#updated").textContent = INDEX.updated ? "Data refreshed " + when(INDEX.updated) : "";
  const groups = {};
  INDEX.companies.forEach((c) => (groups[c.group] ||= []).push(c));
  const sel = $("#company"), keep = sel.value || decodeURIComponent(location.hash.slice(1));
  sel.disabled = false;
  sel.innerHTML = `<option value="">— Select a software company —</option>` + Object.entries(groups).map(([g, cs]) =>
    `<optgroup label="${esc(g)}">${cs.map((c) => `<option value="${esc(c.symbol)}">${esc(c.name)} (${esc(c.nse_code)})</option>`).join("")}</optgroup>`).join("");
  if (!INDEX.companies.length) sel.innerHTML = `<option value="">First data build in progress — refresh in a few minutes</option>`;
  sel.value = keep;
  renderOverview();
}

function renderOverview() {
  const rows = INDEX.companies;
  $("#ovTable").innerHTML = `<thead><tr><th>Company</th><th>Price</th><th>Today</th><th>5-day forecast</th><th>Expected move</th><th>Chance of rise</th><th>Edge vs baseline</th><th>Fundamental view</th></tr></thead><tbody>` +
    rows.map((r) => `<tr class="click" data-s="${esc(r.symbol)}"><td><b>${esc(r.name)}</b> <span class="muted small">${esc(r.nse_code)}</span></td>
      <td>${rs(r.price)}</td><td>${pc(r.day_change_pct, 2)}</td><td>${rs(r.pred_5d)}</td><td>${pc(r.expected_return, 2)}</td>
      <td>${pp(r.prob_up, 0)}</td><td>${r.skill == null ? "—" : pc(r.skill, 1)}</td><td class="l">${tag(r.verdict)}</td></tr>`).join("") + "</tbody>";
  document.querySelectorAll("#ovTable tr.click").forEach((tr) => tr.onclick = () => { location.hash = tr.dataset.s; });
}

// ---------- charts ----------
function axisTicks(lo, hi, n = 5) { const out = []; for (let i = 0; i <= n; i++) out.push(lo + (i / n) * (hi - lo)); return out; }

function drawForecast(svg, r) {
  const W = svg.clientWidth, H = svg.clientHeight; if (!W) return;
  const small = W < 520, f = r.forecast;
  const hist = r.history.slice(-(small ? 30 : 60));
  const pts = hist.map((h) => ({ d: h[0], v: h[1] }));
  const fut = f.path;
  const all = pts.map((p) => p.v).concat(fut.flatMap((p) => [p.low, p.high]));
  let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi - lo) * .08; lo -= pad; hi += pad;
  const L = small ? 46 : 62, R = small ? 10 : 70, T = 14, B = 28, n = pts.length + fut.length;
  const i0 = pts.length - 1, lastV = pts[i0].v, split = L + 0.7 * (W - L - R);
  const x = (i) => i <= i0 ? L + (i / i0) * (split - L) : split + ((i - i0) / fut.length) * (W - R - split);
  const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const histPath = pts.map((p, i) => (i ? "L" : "M") + x(i).toFixed(1) + "," + y(p.v).toFixed(1)).join("");
  const mid = [[i0, lastV], ...fut.map((p, k) => [i0 + k + 1, p.pred])];
  const up = [[i0, lastV], ...fut.map((p, k) => [i0 + k + 1, p.high])], dn = [[i0, lastV], ...fut.map((p, k) => [i0 + k + 1, p.low])];
  const band = up.map((p, k) => (k ? "L" : "M") + x(p[0]) + "," + y(p[1])).join("") + dn.reverse().map((p) => "L" + x(p[0]) + "," + y(p[1])).join("") + "Z";
  const midPath = mid.map((p, k) => (k ? "L" : "M") + x(p[0]) + "," + y(p[1])).join("");
  const ticks = axisTicks(lo, hi, small ? 3 : 5);
  const lastF = fut[fut.length - 1];
  svg.innerHTML = `
    ${ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--line)"/><text x="${L - 6}" y="${y(t) + 4}" font-size="11" text-anchor="end" fill="var(--muted)">${num(t, 0)}</text>`).join("")}
    <rect x="${x(i0)}" y="${T}" width="${W - R - x(i0)}" height="${H - T - B}" fill="var(--band)" opacity=".55"/>
    <text x="${x(i0) + 6}" y="${T + 14}" font-size="11" fill="var(--muted)">${small ? "next 5 days" : "next 5 trading days"}</text>
    <path d="${band}" fill="var(--modelband)"/>
    <line x1="${x(i0)}" x2="${x(n - 1)}" y1="${y(lastV)}" y2="${y(lastV)}" stroke="var(--base)" stroke-width="2" stroke-dasharray="6 5"/>
    <path d="${histPath}" fill="none" stroke="var(--ink)" stroke-width="2"/>
    <path d="${midPath}" fill="none" stroke="var(--model)" stroke-width="2.5"/>
    ${fut.map((p, k) => `<circle cx="${x(i0 + k + 1)}" cy="${y(p.pred)}" r="3.5" fill="var(--model)"/>`).join("")}
    <circle cx="${x(i0)}" cy="${y(lastV)}" r="4" fill="var(--ink)"/>
    ${small ? "" : (() => { let a = y(lastF.pred) + 4, b2 = y(lastV) + 4; if (Math.abs(a - b2) < 15) { if (a <= b2) { a = b2 - 15; } else { a = b2 + 15; } }
      return `<text x="${W - R + 6}" y="${a}" font-size="11.5" font-weight="600" fill="var(--model)">${num(lastF.pred, 0)}</text><text x="${W - R + 6}" y="${b2}" font-size="11" fill="var(--base)">${num(lastV, 0)}</text>`; })()}
    ${fut.map((p, k) => small && k % 2 ? "" : `<text x="${x(i0 + k + 1)}" y="${H - 8}" font-size="10.5" text-anchor="middle" fill="var(--muted)">${new Date(p.date + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short" })}</text>`).join("")}
    <text x="${L}" y="${H - 8}" font-size="11" fill="var(--muted)">${dt(pts[0].d)}</text>
    <text x="${split - 4}" y="${H - 8}" font-size="11" text-anchor="end" fill="var(--muted)">${dt(pts[i0].d)}</text>`;
}

function drawHistory(svg, r, days) {
  const W = svg.clientWidth, H = svg.clientHeight; if (!W) return;
  const end = new Date(r.history[r.history.length - 1][0]); const start = new Date(end); start.setDate(start.getDate() - days);
  const s = start.toISOString().slice(0, 10);
  const pts = r.history.filter((h) => h[0] >= s);
  const vals = pts.map((p) => p[1]); let lo = Math.min(...vals), hi = Math.max(...vals); const pad = (hi - lo) * .06; lo -= pad; hi += pad;
  const small = W < 520, L = small ? 46 : 62, R = 12, T = 12, B = 26;
  const x = (i) => L + (i / (pts.length - 1)) * (W - L - R), y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const line = pts.map((p, i) => (i ? "L" : "M") + x(i).toFixed(1) + "," + y(p[1]).toFixed(1)).join("");
  const chg = vals[vals.length - 1] / vals[0] - 1, col = chg >= 0 ? "var(--up)" : "var(--down)";
  svg.innerHTML = axisTicks(lo, hi, small ? 3 : 4).map((t) => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--line)"/><text x="${L - 6}" y="${y(t) + 4}" font-size="11" text-anchor="end" fill="var(--muted)">${num(t, 0)}</text>`).join("") +
    `<path d="${line}L${x(pts.length - 1)},${H - B}L${L},${H - B}Z" fill="${col}" opacity=".08"/><path d="${line}" fill="none" stroke="${col}" stroke-width="2"/>
     <text x="${L}" y="${H - 7}" font-size="11" fill="var(--muted)">${dt(pts[0][0])}</text><text x="${W - R}" y="${H - 7}" font-size="11" text-anchor="end" fill="var(--muted)">${dt(pts[pts.length - 1][0])}</text>`;
  return chg;
}

function observe(svg, fn) { const ro = new ResizeObserver(fn); ro.observe(svg); observers.push(ro); }

// ---------- detail ----------
function skillSentence(bt) {
  if (!bt) return "Not enough history to backtest this model.";
  const beat = bt.skill > 0.02, tie = Math.abs(bt.skill) <= 0.02;
  return `Backtest, ${dt(bt.from)} – ${dt(bt.to)} (${bt.n} forecasts): typical 5-day error <b>${pp(bt.mae_model_pct)}</b> for the model vs <b>${pp(bt.mae_baseline_pct)}</b> for the baseline; direction right <b>${pp(bt.direction_hit, 0)}</b> of the time (always guessing “up” would score ${pp(bt.up_share, 0)}). ` +
    (beat ? "The model beat the baseline." : tie ? "The model performed about the same as the baseline, so treat the direction as a weak signal." : "The model did <b>worse</b> than the baseline, so lean on the baseline and the range rather than the point forecast.");
}

async function showDetail(sym) {
  observers.forEach((o) => o.disconnect()); observers = [];
  $("#overview").hidden = true; const el = $("#detail"); el.hidden = false; $("#company").value = sym;
  const nm = (INDEX.companies.find((c) => c.symbol === sym) || {}).name || sym;
  el.innerHTML = `<div class="loader big-load" role="status"><span class="spin" aria-hidden="true"></span><div><b>Loading ${esc(nm)}</b><br><span class="muted small">Profile, price history and 5-day forecast…</span></div></div>`;
  $("#go").disabled = true; $("#go").classList.add("busy");
  let r; try { r = await get("data/" + sym + ".json"); } catch { $("#go").disabled = false; $("#go").classList.remove("busy"); el.innerHTML = `<p class="panel" style="margin-top:24px">Couldn't load ${esc(sym)}. Check your connection and try again.</p>`; return; }
  $("#go").disabled = false; $("#go").classList.remove("busy");
  CUR = r;
  const f = r.forecast, last = f.path[f.path.length - 1], p = r.price, pr = r.profile || {}, v = r.valuation || {}, a = r.analyst || {}, q = r.ratios || {};
  const lr = r.live_record;
  el.innerHTML = `
  <div class="head"><div><h1>${esc(r.name)}</h1><div class="muted">NSE: ${esc(r.nse_code)} · ${esc(r.industry || r.sector || "Software")} · ${esc(r.group)}</div></div>
    <div><div class="px">${rs(p.current)}</div><div class="small" style="text-align:right">${pc(p.day_change_pct, 2)} today · <span class="muted">quote ${when(r.quote_time)}</span></div></div></div>

  <div class="hero">
    <div class="panel">
      <h3>Next 5 trading days</h3>
      <div class="muted small">Expected move by ${dts(last.date)}</div>
      <div class="big">${pc(f.expected_return, 2)}</div>
      <div class="kv"><span>Predicted close</span><span>${rs(last.pred)}</span><span>Baseline (no change)</span><span>${rs(f.last_close)}</span>
        <span>80% range</span><span>${rs(last.low, 0)} – ${rs(last.high, 0)}</span><span>Chance price is higher</span><span>${pp(f.prob_up, 0)}</span>
        <span>Daily volatility</span><span>${pp(f.daily_vol, 2)}</span></div>
      <div class="verdict">${skillSentence(f.backtest)}</div>
    </div>
    <div class="panel"><div class="fig" id="fcFig"><svg></svg></div>
      <div class="legend"><span><i style="background:var(--ink)"></i>Actual close</span><span><i style="background:var(--model)"></i>Model forecast</span><span><i style="background:var(--modelband);height:10px"></i>80% range</span><span><i style="background:var(--base)"></i>Baseline (last close)</span></div></div>
  </div>

  <div class="cols" style="margin-top:18px">
    <div class="panel"><h3>Day by day</h3><div class="scroll"><table class="grid"><thead><tr><th>Day</th><th>Predicted close</th><th>vs today</th><th>80% range</th></tr></thead><tbody>
      ${f.path.map((x) => `<tr><td>${dts(x.date)}</td><td>${rs(x.pred)}</td><td>${pc(x.pred / f.last_close - 1, 2)}</td><td class="nowrap">${num(x.low, 0)} – ${num(x.high, 0)}</td></tr>`).join("")}
    </tbody></table></div><p class="muted small">Forecast made from the close of ${dt(f.as_of)}. Baseline for every day: ${rs(f.last_close)}. Weekends and listed NSE holidays are skipped.</p></div>
    <div class="panel"><h3>Profit calculator</h3>
      <div class="calc"><label for="amt">Amount invested (₹)</label><input id="amt" type="number" min="0" step="1000" inputmode="numeric"></div>
      <div id="calcOut"></div></div>
  </div>

  <h2>Analysis</h2>
  <div class="sigs">${r.signals.map((s) => `<div class="sig"><b>${esc(s.name)}</b>${tag(s.tag, s.tag)} <div class="small" style="margin-top:6px">${esc(s.text)}</div></div>`).join("")}</div>
  <p class="muted small">What moves the model most right now: ${f.drivers.map((d) => esc(featureName(d.feature))).join(", ")}. ${esc(f.model)}.</p>

  <h2>Price history</h2>
  <div class="panel"><div class="chips" id="rng">${[["1M", 31], ["6M", 183], ["1Y", 366], ["3Y", 1096], ["5Y", 1830]].map(([k, d]) => `<button class="chip${k === "1Y" ? " on" : ""}" data-d="${d}">${k}</button>`).join("")}<span id="rngChg" class="small" style="align-self:center;margin-left:8px"></span></div>
    <div class="fig short" id="hFig"><svg></svg></div>
    <div style="margin-top:12px"><div class="scroll"><table class="grid"><thead><tr>${Object.keys(r.returns).map((k) => `<th>${k}</th>`).join("")}</tr></thead><tbody><tr>${Object.values(r.returns).map((x) => `<td>${pc(x)}</td>`).join("")}</tr></tbody></table></div>
      <div class="small" style="margin-top:12px;max-width:520px"><b>52-week range</b> ${rs(p.low_52w, 0)} – ${rs(p.high_52w, 0)}
        <div class="range"><i style="left:calc(${Math.max(0, Math.min(100, (p.current - p.low_52w) / (p.high_52w - p.low_52w) * 100))}% - 2px)"></i></div>
        <span class="muted">200-day average ${rs(p.dma_200, 0)}</span></div></div></div>

  <h2>Company profile</h2>
  <div class="cols"><div class="panel"><p class="lead small">${esc(pr.summary || "No description available.")}</p>
      <div class="kv"><span>CEO</span><span>${esc(pr.ceo || "—")}</span><span>Employees</span><span>${pr.employees ? num(pr.employees, 0) : "—"}</span>
      <span>Headquarters</span><span>${esc([pr.city, pr.country].filter(Boolean).join(", ") || "—")}</span><span>Website</span><span>${pr.website ? `<a href="${esc(pr.website)}" target="_blank" rel="noopener">${esc(pr.website.replace(/^https?:\/\//, ""))}</a>` : "—"}</span></div></div>
    <div class="panel"><h3>Key numbers</h3><div class="kv">
      ${[["Market cap", cr(p.market_cap)], ["P/E (TTM)", num(q.pe_ttm, 1)], ["Forward P/E", num(pr.forward_pe, 1)], ["P/B", num(q.pb, 1)], ["EV/EBITDA", num(q.ev_ebitda, 1)],
         ["ROE", pp(q.roe)], ["Operating margin", pp(q.operating_margin)], ["Net margin", pp(pr.profit_margin)], ["Revenue growth (YoY)", pp(pr.revenue_growth)],
         ["Dividend yield", pr.dividend_yield == null ? "—" : (pr.dividend_yield > 1 ? pr.dividend_yield.toFixed(2) + "%" : pp(pr.dividend_yield, 2))], ["Beta", num(pr.beta, 2)],
         ["Promoter / insider holding", pp(q.insider_pct)], ["Institutional holding", pp(q.institution_pct)]].map(([k, x]) => `<span>${k}</span><span>${x}</span>`).join("")}</div></div></div>

  <h2>Quarterly results</h2>
  <div class="panel scroll"><table class="grid"><thead><tr><th>Quarter ended</th><th>Revenue</th><th>EBITDA</th><th>Net profit</th><th>EPS (₹)</th></tr></thead><tbody>
    ${(r.quarters || []).map((x) => `<tr><td>${dt(x.period)}</td><td>${cr(x.revenue)}</td><td>${cr(x.ebitda)}</td><td>${cr(x.net_profit)}</td><td>${num(x.eps)}</td></tr>`).join("") || "<tr><td class='muted'>Not available</td></tr>"}</tbody></table></div>

  <h2>Fundamental view (12 months)</h2>
  <div class="cols"><div class="panel"><div class="kv"><span>Fair value today</span><span>${rs(v.fair_value)} ${v.fair_value ? pc(v.fair_value / p.current - 1) : ""}</span>
      <span>12m bear / base / bull</span><span>${v.targets ? `${rs(v.targets.bear, 0)} / ${rs(v.targets.base, 0)} / ${rs(v.targets.bull, 0)}` : "—"}</span>
      <span>Verdict</span><span>${tag(v.verdict)}</span><span>Analyst consensus</span><span>${a.mean ? `${rs(a.mean, 0)} (${a.count || "?"} analysts)` : "—"}</span>
      <span>Fundamentals score</span><span>${r.score.score}/100 · ${esc(r.score.outlook)}</span></div>
      <p class="muted small">${Object.entries(v.methods || {}).map(([k, m]) => `${({ pe: "P/E", ev_ebitda: "EV/EBITDA", dcf: "DCF", pb: "P/B" })[k]}: ${rs(m.value, 0)}${m.weight ? ` (${Math.round(m.weight * 100)}%)` : ""}`).join(" · ")}. Growth ${pp(v.growth)} (${esc(v.growth_source)}). ${esc((v.notes || []).join(" "))}</p></div>
    <div class="panel"><h3>Peers</h3><table class="grid"><thead><tr><th>Peer</th><th>P/E</th><th>EV/EBITDA</th><th>P/B</th></tr></thead><tbody>
      ${(r.peers || []).map((x) => `<tr><td>${esc(x.name || x.symbol)}</td><td>${num(x.pe, 1)}</td><td>${num(x.ev_ebitda, 1)}</td><td>${num(x.pb, 1)}</td></tr>`).join("")}</tbody></table></div></div>

  <h2>Prediction track record</h2>
  <div class="panel">${lr ? `<p class="small">Live record over ${lr.n} completed forecasts: model error ${pp(lr.mae_model)} vs baseline ${pp(lr.mae_baseline)} · direction right ${pp(lr.direction_hit, 0)} · actual inside 80% range ${pp(lr.in_band, 0)}.</p>` : `<p class="small muted">Live predictions are saved every trading day; each one is scored once its fifth day has closed.</p>`}
    <div class="scroll"><table class="grid"><thead><tr><th>Forecast made</th><th>Close then</th><th>Predicted day-5</th><th>Actual day-5</th><th>Model error</th><th>Baseline error</th><th>Direction</th></tr></thead><tbody>
    ${r.predictions.slice().reverse().slice(0, 15).map((x) => { const e = x.path[x.path.length - 1], rr = x.result;
      return `<tr><td>${dt(x.made)}</td><td>${rs(x.last_close)}</td><td>${rs(e.pred)}</td><td>${e.actual != null && rr ? rs(e.actual) : `<span class="muted">due ${dt(e.date)}</span>`}</td>
      <td>${rr ? pp(Math.abs(rr.pred_err)) : "—"}</td><td>${rr ? pp(Math.abs(rr.base_err)) : "—"}</td><td>${rr ? (rr.direction_ok ? '<span class="up">✓ right</span>' : '<span class="down">✗ wrong</span>') : "—"}</td></tr>`; }).join("")}</tbody></table></div></div>

  <h2>Recent news</h2>
  <div class="panel">${(r.news || []).map((x) => `<div style="padding:7px 0;border-bottom:1px solid var(--line)">${tag(x.tag)} <a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a> <span class="muted small">${esc(x.source || "")} ${x.date ? "· " + dt(String(x.date).slice(0, 10)) : ""}</span></div>`).join("") || "<span class='muted'>No recent news.</span>"}
    <p class="muted small">Tags come from keywords in the headline, not a reading of the article.</p></div>
  <p class="muted small" style="margin-top:18px">Source: ${esc(r.source)} · refreshed ${when(r.updated)}. Research output based on stated assumptions, not investment advice.</p>`;

  const fsvg = $("#fcFig svg"); observe(fsvg, () => drawForecast(fsvg, r));
  let days = 366; const hsvg = $("#hFig svg");
  const redraw = () => { const c = drawHistory(hsvg, r, days); if (c != null) $("#rngChg").innerHTML = pc(c) + " over the period"; };
  observe(hsvg, redraw);
  document.querySelectorAll("#rng .chip").forEach((b) => b.onclick = () => { document.querySelectorAll("#rng .chip").forEach((c) => c.classList.remove("on")); b.classList.add("on"); days = +b.dataset.d; redraw(); });
  let saved = 100000; try { saved = +localStorage.getItem("amt") || saved; } catch {}
  const amt = $("#amt"); amt.value = saved; amt.oninput = calc; calc();
  window.scrollTo({ top: 0 });
}

function featureName(k) {
  return ({ r1: "yesterday's move", r5: "last week's move", r20: "1-month trend", r60: "3-month trend", vol20: "recent volatility",
    sma20: "distance from 20-day average", sma50: "distance from 50-day average", rsi: "RSI", rel20: "strength vs Nifty IT" })[k] || k;
}

function calc() {
  const r = CUR; if (!r) return;
  const A = Math.max(0, +$("#amt").value || 0); try { localStorage.setItem("amt", A); } catch {}
  const f = r.forecast, e = f.path[f.path.length - 1], sh = Math.floor(A / f.last_close), cost = sh * f.last_close;
  if (!sh) { $("#calcOut").innerHTML = `<p class="small muted">Enter at least ${rs(f.last_close)} to buy one share.</p>`; return; }
  const pl = (px) => sh * (px - f.last_close);
  $("#calcOut").innerHTML = `<div class="kv"><span>Shares at ${rs(f.last_close)}</span><span>${num(sh, 0)} (${rs(cost, 0)})</span>
    <span>Expected profit / loss by ${dts(e.date)}</span><span>${pl(e.pred) >= 0 ? '<span class="up">' : '<span class="down">'}${pl(e.pred) >= 0 ? "+" : "−"}₹${num(Math.abs(pl(e.pred)), 0)}</span></span>
    <span>80% range</span><span class="nowrap">${pl(e.low) < 0 ? "−" : "+"}₹${num(Math.abs(pl(e.low)), 0)} to ${pl(e.high) < 0 ? "−" : "+"}₹${num(Math.abs(pl(e.high)), 0)}</span>
    <span>Baseline (no change)</span><span>₹0</span></div>
    <p class="muted small">Before brokerage, STT and other charges. One in five outcomes falls outside the range.</p>`;
}

function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (h) showDetail(h);
  else { observers.forEach((o) => o.disconnect()); $("#detail").hidden = true; $("#overview").hidden = false; $("#company").value = ""; }
}
$("#company").onchange = (e) => { if (e.target.value) location.hash = e.target.value; };
$("#go").onclick = () => { const v = $("#company").value; if (v) { if (location.hash.slice(1) === v) showDetail(v); else location.hash = v; } };
window.addEventListener("hashchange", route);
loadIndex().then(route);
setInterval(loadIndex, 10 * 60 * 1000);
}
