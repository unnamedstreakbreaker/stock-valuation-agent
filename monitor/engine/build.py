"""Build dashboard data for NSE-listed software/IT companies.

  python -m engine.build            # all companies
  python -m engine.build TCS.NS     # one company

Writes docs/data/<SYMBOL>.json and docs/data/index.json.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import sys
import traceback

import pandas as pd
import yfinance as yf

from .fetch import gather, resolve
from .predict import forecast, signals
from .valuation import score, tag_news, value

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"

# Nifty IT constituents first, then other NSE-listed software / IT services companies
UNIVERSE = [
    ("TCS.NS", "Tata Consultancy Services", "Nifty IT"), ("INFY.NS", "Infosys", "Nifty IT"),
    ("HCLTECH.NS", "HCL Technologies", "Nifty IT"), ("WIPRO.NS", "Wipro", "Nifty IT"),
    ("TECHM.NS", "Tech Mahindra", "Nifty IT"), ("LTM.NS", "LTM (formerly LTIMindtree)", "Nifty IT"),
    ("PERSISTENT.NS", "Persistent Systems", "Nifty IT"), ("COFORGE.NS", "Coforge", "Nifty IT"),
    ("MPHASIS.NS", "Mphasis", "Nifty IT"), ("OFSS.NS", "Oracle Financial Services Software", "Nifty IT"),
    ("KPITTECH.NS", "KPIT Technologies", "Other NSE software"), ("TATAELXSI.NS", "Tata Elxsi", "Other NSE software"),
    ("LTTS.NS", "L&T Technology Services", "Other NSE software"), ("TATATECH.NS", "Tata Technologies", "Other NSE software"),
    ("CYIENT.NS", "Cyient", "Other NSE software"), ("SONATSOFTW.NS", "Sonata Software", "Other NSE software"),
    ("BSOFT.NS", "Birlasoft", "Other NSE software"), ("ZENSARTECH.NS", "Zensar Technologies", "Other NSE software"),
    ("MASTEK.NS", "Mastek", "Other NSE software"), ("HAPPSTMNDS.NS", "Happiest Minds Technologies", "Other NSE software"),
    ("NEWGEN.NS", "Newgen Software", "Other NSE software"), ("INTELLECT.NS", "Intellect Design Arena", "Other NSE software"),
]
PEERS = ["TCS.NS", "INFY.NS", "HCLTECH.NS", "WIPRO.NS", "TECHM.NS"]
NSE_HOLIDAYS = ["2026-12-25", "2027-01-26"]  # extend as NSE publishes its calendar
BENCH = "^CNXIT"


def now_iso():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def ret(close: pd.Series, days: int):
    s = close[close.index <= close.index[-1] - pd.Timedelta(days=days)]
    return float(close.iloc[-1] / s.iloc[-1] - 1) if len(s) else None


def track(old: dict | None, fc: dict, close: pd.Series) -> list[dict]:
    """Keep one prediction per as-of day and fill in actual closes once they exist."""
    preds = [p for p in (old or {}).get("predictions", []) if p["made"] != fc["as_of"]]
    preds.append({"made": fc["as_of"], "last_close": fc["last_close"], "expected_return": fc["expected_return"],
                  "path": [{k: p[k] for k in ("date", "pred", "low", "high")} for p in fc["path"]]})
    byday = {str(i.date()): float(v) for i, v in close.items()}
    for p in preds:
        for q in p["path"]:
            if q["date"] in byday:
                q["actual"] = byday[q["date"]]
        last = p["path"][-1]
        if "actual" in last:
            p["result"] = {"pred_err": last["pred"] / last["actual"] - 1,
                           "base_err": p["last_close"] / last["actual"] - 1,
                           "direction_ok": (last["pred"] >= p["last_close"]) == (last["actual"] >= p["last_close"]),
                           "in_band": last["low"] <= last["actual"] <= last["high"]}
    return sorted(preds, key=lambda p: p["made"])[-40:]


def build_one(sym: str, name: str, group: str, bench: pd.Series | None) -> dict:
    peers = [p for p in PEERS if p != sym][:4]
    d = gather(sym, peers)
    close, vol = d.pop("_close"), d.pop("_volume")
    if close is None or len(close) < 300:
        raise RuntimeError(f"not enough history for {sym}")
    close = close.copy()
    close.index = (close.index.tz_localize(None) if close.index.tz is not None else close.index).normalize()
    fc = forecast(close, bench, NSE_HOLIDAYS)
    sig = signals(close, bench)
    news = [{**n, "tag": tag_news(n["title"])} for n in d.pop("news", [])]
    v = value(d)
    s = score(d, sum(n["tag"] == "positive" for n in news[:6]), sum(n["tag"] == "negative" for n in news[:6]))
    f = DATA / (sym + ".json")
    old = json.loads(f.read_text()) if f.exists() else None
    price = d.get("price") or float(close.iloc[-1])
    hist = [[str(i.date()), round(float(c), 2)] for i, c in close.items()]
    vols = [[str(i.date()), int(x)] for i, x in vol.tail(260).items()] if vol is not None else []
    rep = {
        "symbol": sym, "nse_code": sym.replace(".NS", ""), "name": d.get("name") or name, "group": group,
        "updated": now_iso(), "quote_time": d.get("quote_time"), "source": "Yahoo Finance (NSE quotes, via yfinance)",
        "sector": d.get("sector"), "industry": d.get("industry"), "currency": d.get("currency") or "INR",
        "price": {"current": price, "prev_close": d["profile"].get("prev_close"),
                  "day_change_pct": (d["profile"].get("day_change_pct") or 0) / 100 if d["profile"].get("day_change_pct") is not None else None,
                  "high_52w": d.get("high_52w"), "low_52w": d.get("low_52w"), "dma_200": d.get("dma_200"),
                  "market_cap": d.get("market_cap")},
        "profile": d["profile"],
        "returns": {k: ret(close, n) for k, n in (("1W", 7), ("1M", 30), ("3M", 91), ("6M", 182), ("1Y", 365), ("3Y", 1095), ("5Y", 1820))},
        "forecast": fc, "signals": sig,
        "valuation": {"fair_value": v["fair_value"], "targets": v["targets"], "verdict": v["verdict"],
                      "growth": v["growth"], "growth_source": v["growth_source"], "notes": v["notes"],
                      "methods": {k: {"value": m["value"], "detail": m["detail"], "weight": m.get("weight")} for k, m in v["methods"].items()}},
        "score": s, "analyst": d.get("analyst"),
        "ratios": {k: d.get(k) for k in ("eps_ttm", "pe_ttm", "pb", "ev_ebitda", "roe", "roce", "operating_margin",
                                          "debt_to_equity", "fcf_ttm", "revenue_cagr_3y", "profit_cagr_3y",
                                          "insider_pct", "institution_pct")},
        "quarters": d.get("quarters", []), "peers": d.get("peers", []), "news": news,
        "history": hist, "volume": vols,
    }
    rep["predictions"] = track(old, fc, close)
    done = [p["result"] for p in rep["predictions"] if "result" in p]
    rep["live_record"] = None if not done else {
        "n": len(done),
        "mae_model": sum(abs(r["pred_err"]) for r in done) / len(done),
        "mae_baseline": sum(abs(r["base_err"]) for r in done) / len(done),
        "direction_hit": sum(r["direction_ok"] for r in done) / len(done),
        "in_band": sum(r["in_band"] for r in done) / len(done)}
    f.write_text(json.dumps(rep, separators=(",", ":"), default=str))
    return rep


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    DATA.mkdir(parents=True, exist_ok=True)
    try:
        bench = yf.Ticker(BENCH).history(period="5y")["Close"].dropna()
        bench.index = (bench.index.tz_localize(None) if bench.index.tz is not None else bench.index).normalize()
        bench = bench[~bench.index.duplicated()]
    except Exception:
        bench = None
    todo = [u for u in UNIVERSE if not argv or u[0] in argv]
    idx_file = DATA / "index.json"
    prev = {c["symbol"]: c for c in json.loads(idx_file.read_text()).get("companies", [])} if idx_file.exists() else {}
    rows, failed = {}, []
    for sym, name, group in todo:
        try:
            try:
                r = build_one(sym, name, group, bench)
            except Exception:
                # ticker may have changed (renames/mergers): look the company up by name on NSE
                hit = resolve(name)
                if not hit or not hit["symbol"].endswith(".NS") or hit["symbol"] == sym:
                    raise
                print(f"{sym} not found, using {hit['symbol']} ({hit['name']})")
                r = build_one(hit["symbol"], name, group, bench)
                sym = r["symbol"]
            fc = r["forecast"]
            rows[sym] = {"symbol": sym, "nse_code": r["nse_code"], "name": r["name"], "group": group,
                         "price": r["price"]["current"], "day_change_pct": r["price"]["day_change_pct"],
                         "pred_5d": fc["path"][-1]["pred"], "expected_return": fc["expected_return"],
                         "prob_up": fc["prob_up"], "skill": (fc["backtest"] or {}).get("skill"),
                         "direction_hit": (fc["backtest"] or {}).get("direction_hit"),
                         "fair_value": r["valuation"]["fair_value"], "verdict": r["valuation"]["verdict"],
                         "as_of": fc["as_of"], "updated": r["updated"]}
            print("ok", sym)
        except Exception:
            traceback.print_exc()
            failed.append(sym)
            print("FAILED", sym)
    # keep previous rows for companies that failed this run
    allrows = list(rows.values()) + [r for s, r in prev.items() if s not in rows and s in failed]
    idx_file.write_text(json.dumps({"updated": now_iso(), "benchmark": "Nifty IT",
                                    "companies": [r for r in allrows if r], "failed": failed}, indent=1, default=str))
    return 0 if len(failed) < len(todo) else 1


if __name__ == "__main__":
    sys.exit(main())
