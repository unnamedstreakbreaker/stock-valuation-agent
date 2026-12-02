"""Entry point.

  python -m engine.run add "<company name or ticker>" [--peers A.NS,B.NS]
  python -m engine.run remove "<company name or ticker>"
  python -m engine.run refresh

Writes docs/data/<SYMBOL>.json, docs/data/index.json and result.md (used for issue comments).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import sys
import traceback

from .valuation import confidence, score, tag_news, value

ROOT = pathlib.Path(__file__).resolve().parents[1]
WATCH = ROOT / "watchlist.json"
DATA = ROOT / "docs" / "data"
RESULT = ROOT / "result.md"

KEY_FIELDS = {
    "price": "Current price", "eps_ttm": "TTM EPS", "ebitda_ttm": "TTM EBITDA", "fcf_ttm": "TTM free cash flow",
    "net_debt": "Net debt", "shares": "Shares outstanding", "roe": "ROE", "roce": "ROCE",
    "operating_margin": "Operating margin", "debt_to_equity": "Debt/equity", "ocf_to_net_profit": "OCF / net profit",
    "profit_cagr_3y": "3y profit CAGR", "revenue_cagr_3y": "3y revenue CAGR", "pe_5y_median": "5y median P/E",
    "consensus_eps_growth": "Consensus EPS growth", "dma_200": "200-DMA", "insider_pct": "Promoter/insider holding",
    "institution_pct": "Institutional holding", "return_1y": "1y return", "bench_return_1y": "Benchmark 1y return",
}
ALWAYS_GAPS = ["Promoter pledge % and 1y change", "FII/DII 1y change"]


def now_iso():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def load_watch():
    return json.loads(WATCH.read_text()) if WATCH.exists() else []


def save_watch(w):
    WATCH.write_text(json.dumps(w, indent=2) + "\n")


def fname(symbol):
    return symbol.replace("^", "_").replace("/", "_") + ".json"


def build(entry: dict) -> dict:
    from .fetch import gather
    d = gather(entry["symbol"], entry.get("peers"))
    news = [{**n, "tag": tag_news(n["title"])} for n in d.pop("news", [])]
    pos = sum(n["tag"] == "positive" for n in news[:6])
    neg = sum(n["tag"] == "negative" for n in news[:6])
    v = value(d)
    s = score(d, pos, neg)
    gaps = [label for k, label in KEY_FIELDS.items() if d.get(k) is None] + ALWAYS_GAPS
    if not entry.get("peers"):
        gaps.append("Peer set (own historical multiples used instead; add peers to refine)")
    if d.get("financial_currency") and d.get("currency") and d["financial_currency"] != d["currency"]:
        v["notes"].append(f"Financials reported in {d['financial_currency']} but quoted in {d['currency']}: "
                          "per-share values may be off; treat targets with caution.")
        gaps.append("Currency mismatch between financials and quote")
    if not d.get("analyst", {}).get("mean"):
        gaps.append("Analyst consensus target")
    conf = confidence(len(v["used"]), len(gaps))
    if any("Currency mismatch" in g for g in gaps):
        conf = "Low"

    price = d.get("price")
    pct = (lambda x: (x / price - 1) if x and price else None)
    targets = v["targets"] or {}
    market = None
    if d.get("bench_last") and d.get("bench_dma_200"):
        above = d["bench_last"] > d["bench_dma_200"]
        market = (f"{d['benchmark']} is {'above' if above else 'below'} its 200-day average "
                  f"({d['bench_last']:,.0f} vs {d['bench_dma_200']:,.0f})"
                  + (f"; 1y return {d['bench_return_1y']:.1%}." if d.get("bench_return_1y") is not None else "."))

    positives, risks = [], []
    if d.get("roe") and d["roe"] >= 0.15: positives.append(f"High ROE ({d['roe']:.1%})")
    if d.get("operating_margin") and d["operating_margin"] >= 0.15: positives.append(f"Healthy operating margin ({d['operating_margin']:.1%})")
    if v["growth"] >= 0.10: positives.append(f"Growth assumption {v['growth']:.1%} ({v['growth_source']})")
    if d.get("debt_to_equity") is not None and d["debt_to_equity"] < 0.5 and not d.get("is_financial"): positives.append("Low leverage")
    if price and d.get("dma_200") and price > d["dma_200"]: positives.append("Trading above 200-DMA")
    if d.get("return_1y") is not None and d.get("bench_return_1y") is not None:
        (positives if d["return_1y"] > d["bench_return_1y"] else risks).append(
            f"1y return {d['return_1y']:.1%} vs {d['benchmark']} {d['bench_return_1y']:.1%}")
    if price and d.get("dma_200") and price < d["dma_200"]: risks.append("Trading below 200-DMA")
    if v["growth"] < 0.05: risks.append(f"Low growth assumption {v['growth']:.1%}")
    if v["verdict"] == "Overvalued": risks.append("Price above model fair value")
    risks += [n["title"] for n in news if n["tag"] == "negative"][:3]

    return {
        "symbol": entry["symbol"], "name": d["name"], "query": entry.get("query"),
        "exchange": d.get("exchange"), "currency": d.get("currency"), "sector": d.get("sector"),
        "industry": d.get("industry"), "is_financial": d.get("is_financial"), "updated": now_iso(),
        "quote_time": d.get("quote_time"), "data_source": "Yahoo Finance (via yfinance)",
        "price": {"current": price, "high_52w": d.get("high_52w"), "low_52w": d.get("low_52w"),
                  "dma_200": d.get("dma_200"), "market_cap": d.get("market_cap")},
        "valuation": {**v, "upside": {"fair": pct(v["fair_value"]), "bear": pct(targets.get("bear")),
                                      "base": pct(targets.get("base")), "bull": pct(targets.get("bull"))}},
        "analyst": d.get("analyst"), "score": s, "confidence": conf,
        "ratios": {k: d.get(k) for k in ("eps_ttm", "pe_ttm", "pb", "ev_ebitda", "roe", "roce", "operating_margin",
                                          "debt_to_equity", "ocf_to_net_profit", "fcf_ttm", "net_debt", "shares",
                                          "revenue_cagr_3y", "profit_cagr_3y", "pe_5y_median", "ev_ebitda_hist_median",
                                          "consensus_eps_growth", "insider_pct", "institution_pct",
                                          "return_1y", "return_3y", "bench_return_1y", "bench_return_3y")},
        "benchmark": d.get("benchmark"), "quarters": d.get("quarters", []), "peers": d.get("peers", []),
        "market": market, "news": news, "positives": positives, "risks": risks,
        "data_gaps": gaps, "chart": d.get("chart", []),
    }


def monitor(report: dict, old: dict | None) -> dict:
    """Keep the first prediction, daily history, and alerts."""
    today = dt.date.today().isoformat()
    v, p = report["valuation"], report["price"]["current"]
    t = v.get("targets") or {}
    snap = {"date": today, "price": p, "fair": v.get("fair_value"), "bear": t.get("bear"),
            "base": t.get("base"), "bull": t.get("bull"), "verdict": v.get("verdict"),
            "score": report["score"]["score"]}
    first = (old or {}).get("first_prediction") or {**snap, "time": report["updated"]}
    hist = [h for h in (old or {}).get("history", []) if h["date"] != today] + [snap]
    alerts = list((old or {}).get("alerts", []))
    prev = (old or {}).get("history", [])[-1] if (old or {}).get("history") else None

    def alert(kind, msg):
        alerts.append({"time": report["updated"], "type": kind, "message": msg})

    if old is None:
        alert("info", f"Monitoring started at {p:,.2f}; base 12m target {t.get('base') or 0:,.2f}.")
    if prev and p and prev.get("price"):
        mv = p / prev["price"] - 1
        if abs(mv) >= 0.05:
            alert("move", f"Price moved {mv:+.1%} since last check ({prev['price']:,.2f} -> {p:,.2f}).")
        if prev.get("verdict") and v.get("verdict") and prev["verdict"] != v["verdict"]:
            alert("verdict", f"Verdict changed: {prev['verdict']} -> {v['verdict']}.")
        for name in ("bull", "base"):
            lvl = first.get(name)
            if lvl and prev["price"] < lvl <= p:
                alert("target", f"Price crossed the original {name} target {lvl:,.2f}.")
        lvl = first.get("bear")
        if lvl and prev["price"] > lvl >= p:
            alert("target", f"Price fell below the original bear target {lvl:,.2f}.")
    progress = None
    if first.get("base") and first.get("price") and p and first["base"] != first["price"]:
        progress = (p - first["price"]) / (first["base"] - first["price"])
    report["first_prediction"] = first
    report["tracking"] = {"since": first.get("date"), "change_since_start": (p / first["price"] - 1) if p and first.get("price") else None,
                          "progress_to_base_target": progress}
    report["history"] = hist[-400:]
    report["alerts"] = alerts[-60:]
    return report


def write_index(w):
    rows = []
    for e in w:
        f = DATA / fname(e["symbol"])
        if not f.exists():
            continue
        r = json.loads(f.read_text())
        v = r["valuation"]
        rows.append({"symbol": r["symbol"], "name": r["name"], "exchange": r["exchange"], "currency": r["currency"],
                     "current": r["price"]["current"], "fair": v.get("fair_value"), "targets": v.get("targets"),
                     "upside_base": v["upside"].get("base"), "verdict": v.get("verdict"),
                     "score": r["score"]["score"], "outlook": r["score"]["outlook"], "confidence": r["confidence"],
                     "updated": r["updated"], "alerts": len(r.get("alerts", [])),
                     "last_alert": (r.get("alerts") or [None])[-1]})
    rows.sort(key=lambda x: (x["upside_base"] is None, -(x["upside_base"] or 0)))
    (DATA / "index.json").write_text(json.dumps({"updated": now_iso(), "companies": rows}, indent=1))


def refresh_one(entry) -> dict:
    f = DATA / fname(entry["symbol"])
    old = json.loads(f.read_text()) if f.exists() else None
    rep = monitor(build(entry), old)
    f.write_text(json.dumps(rep, indent=1, default=str))
    return rep


def fmt(x, pct=False):
    if x is None:
        return "n/a"
    return f"{x:+.1%}" if pct else f"{x:,.2f}"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["add", "remove", "refresh"])
    ap.add_argument("query", nargs="?")
    ap.add_argument("--peers", default="")
    a = ap.parse_args(argv)
    DATA.mkdir(parents=True, exist_ok=True)
    w = load_watch()
    out, code = [], 0

    if a.cmd == "add":
        from .fetch import resolve
        q = (a.query or "").strip()
        r = resolve(q) if q else None
        if not r:
            out.append(f"❌ **{q or '(empty)'}** is not a valid listed company on Yahoo Finance. "
                       "Try the full company name or the ticker (e.g. `RELIANCE.NS`, `AAPL`).")
            code = 1
        else:
            peers = [p.strip().upper() for p in a.peers.split(",") if p.strip()]
            entry = next((e for e in w if e["symbol"] == r["symbol"]), None)
            if entry is None:
                entry = {"symbol": r["symbol"], "query": q, "peers": peers, "added": now_iso()}
                w.append(entry)
            elif peers:
                entry["peers"] = peers
            save_watch(w)
            rep = refresh_one(entry)
            v = rep["valuation"]; t = v.get("targets") or {}
            out += [f"✅ **{q}** validated as **{r['name']}** (`{r['symbol']}`, {r['exchange']}).", "",
                    f"| Current | Fair value | Bear | Base | Bull | Verdict |", "|---|---|---|---|---|---|",
                    f"| {fmt(rep['price']['current'])} | {fmt(v.get('fair_value'))} | {fmt(t.get('bear'))} | "
                    f"{fmt(t.get('base'))} ({fmt(v['upside'].get('base'), True)}) | {fmt(t.get('bull'))} | {v.get('verdict') or 'n/a'} |",
                    "", f"Score {rep['score']['score']}/100 ({rep['score']['outlook']}), confidence {rep['confidence']}. "
                    "Now monitored on every scheduled refresh.",
                    "", "_Research output based on stated assumptions, not investment advice._"]
    elif a.cmd == "remove":
        q = (a.query or "").strip().upper()
        keep = [e for e in w if e["symbol"].upper() != q and (e.get("query") or "").upper() != q]
        gone = [e for e in w if e not in keep]
        for e in gone:
            (DATA / fname(e["symbol"])).unlink(missing_ok=True)
        save_watch(keep); w = keep
        out.append(f"Removed {', '.join(e['symbol'] for e in gone)}." if gone else f"`{q}` was not in the watchlist.")
    else:
        for e in w:
            try:
                refresh_one(e)
                out.append(f"- {e['symbol']}: ok")
            except Exception:
                traceback.print_exc()
                out.append(f"- {e['symbol']}: failed")
    write_index(w)
    RESULT.write_text("\n".join(out) + "\n")
    print("\n".join(out))
    return code


if __name__ == "__main__":
    sys.exit(main())
