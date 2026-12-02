"""Market data via Yahoo Finance (yfinance). Runs inside GitHub Actions."""
from __future__ import annotations

import datetime as dt
import re

import pandas as pd
import yfinance as yf

from .valuation import _num, _median


def _info(t) -> dict:
    try:
        return t.info or {}
    except Exception:
        return {}


def _row(df, *names):
    if df is None or getattr(df, "empty", True):
        return None
    for n in names:
        if n in df.index:
            s = df.loc[n]
            s = s[~s.index.duplicated()]
            return s.dropna().sort_index()
    return None


def _last_price(t) -> float | None:
    try:
        h = t.history(period="5d")
        if not h.empty:
            return float(h["Close"].dropna().iloc[-1])
    except Exception:
        pass
    return None


def resolve(query: str) -> dict | None:
    """Validate a company name / ticker against Yahoo Finance listings.

    Returns {symbol, name, exchange, price} or None if no listed equity matches.
    """
    q = query.strip()
    candidates: list[dict] = []
    if re.fullmatch(r"[A-Za-z0-9.\-&^]{1,20}", q):
        candidates.append({"symbol": q.upper(), "name": None, "exchange": None})
    try:
        res = yf.Search(q, max_results=10, news_count=0).quotes
    except Exception:
        res = []
    eq = [r for r in res if r.get("quoteType") == "EQUITY"]
    if eq:
        top = eq[0]
        # prefer the NSE listing of the same company over BSE
        if top.get("symbol", "").endswith(".BO"):
            ns = top["symbol"][:-3] + ".NS"
            if any(r.get("symbol") == ns for r in eq):
                top = next(r for r in eq if r.get("symbol") == ns)
        candidates.insert(0 if not candidates else 1, {
            "symbol": top["symbol"], "name": top.get("longname") or top.get("shortname"),
            "exchange": top.get("exchDisp") or top.get("exchange")})
    for c in candidates:
        t = yf.Ticker(c["symbol"])
        p = _last_price(t)
        if p:
            info = _info(t)
            if info.get("quoteType") not in (None, "EQUITY"):
                continue
            return {"symbol": c["symbol"],
                    "name": c["name"] or info.get("longName") or info.get("shortName") or c["symbol"],
                    "exchange": c["exchange"] or info.get("fullExchangeName") or info.get("exchange"),
                    "price": p}
    return None


def _cagr(series, years=3):
    if series is None or len(series) < years + 1:
        return None
    a, b = _num(series.iloc[-(years + 1)]), _num(series.iloc[-1])
    if a and b and a > 0 and b > 0:
        return (b / a) ** (1 / years) - 1
    return None


def _price_on(hist_close: pd.Series, when) -> float | None:
    try:
        s = hist_close[hist_close.index <= pd.Timestamp(when).tz_localize(hist_close.index.tz)]
        return float(s.iloc[-1]) if len(s) else None
    except Exception:
        return None


def _ret(close: pd.Series, days: int):
    if close is None or len(close) < 2:
        return None
    end = close.index[-1]
    s = close[close.index <= end - pd.Timedelta(days=days)]
    if not len(s):
        return None
    return float(close.iloc[-1] / s.iloc[-1] - 1)


def _news(t):
    out = []
    try:
        items = t.news or []
    except Exception:
        items = []
    for n in items[:8]:
        c = n.get("content") if isinstance(n.get("content"), dict) else n
        title = c.get("title")
        if not title:
            continue
        url = (c.get("canonicalUrl") or {}).get("url") or c.get("link")
        pub = c.get("pubDate") or c.get("providerPublishTime")
        if isinstance(pub, (int, float)):
            pub = dt.datetime.fromtimestamp(pub, dt.timezone.utc).isoformat()
        src = (c.get("provider") or {}).get("displayName") or c.get("publisher")
        out.append({"title": title, "url": url, "date": pub, "source": src})
    return out


def peer_multiples(peers: list[str]) -> dict:
    pe, ev, pb, rows = [], [], [], []
    for p in peers or []:
        i = _info(yf.Ticker(p))
        r = {"symbol": p, "name": i.get("shortName"), "pe": _num(i.get("trailingPE")),
             "ev_ebitda": _num(i.get("enterpriseToEbitda")), "pb": _num(i.get("priceToBook"))}
        rows.append(r)
        pe.append(r["pe"]); ev.append(r["ev_ebitda"]); pb.append(r["pb"])
    return {"peer_pe": [x for x in pe if x], "peer_ev_ebitda": [x for x in ev if x],
            "peer_pb": [x for x in pb if x], "peers": rows}


def gather(symbol: str, peers: list[str] | None = None) -> dict:
    t = yf.Ticker(symbol)
    info = _info(t)
    d: dict = {"symbol": symbol}
    hist = t.history(period="5y", auto_adjust=False)
    close = hist["Close"].dropna() if not hist.empty else None

    d["name"] = info.get("longName") or info.get("shortName") or symbol
    d["currency"] = info.get("currency")
    d["financial_currency"] = info.get("financialCurrency")
    d["exchange"] = info.get("fullExchangeName") or info.get("exchange")
    d["is_india"] = symbol.endswith((".NS", ".BO")) or info.get("country") == "India"
    d["sector"], d["industry"] = info.get("sector"), info.get("industry")
    ind = (d["industry"] or "").lower()
    d["is_financial"] = d["sector"] == "Financial Services" and any(
        k in ind for k in ("bank", "credit", "mortgage", "financing"))

    d["price"] = _num(info.get("currentPrice") or info.get("regularMarketPrice")) or (
        float(close.iloc[-1]) if close is not None and len(close) else None)
    ts = info.get("regularMarketTime")
    d["quote_time"] = (dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat() if isinstance(ts, (int, float))
                       else (close.index[-1].isoformat() if close is not None and len(close) else None))
    last_year = close[close.index >= close.index[-1] - pd.Timedelta(days=365)] if close is not None else None
    d["high_52w"] = _num(info.get("fiftyTwoWeekHigh")) or (float(last_year.max()) if last_year is not None and len(last_year) else None)
    d["low_52w"] = _num(info.get("fiftyTwoWeekLow")) or (float(last_year.min()) if last_year is not None and len(last_year) else None)
    d["dma_200"] = _num(info.get("twoHundredDayAverage")) or (
        float(close.tail(200).mean()) if close is not None and len(close) >= 200 else None)
    d["market_cap"] = _num(info.get("marketCap"))
    d["profile"] = {k: info.get(v) for k, v in {
        "summary": "longBusinessSummary", "employees": "fullTimeEmployees", "website": "website",
        "city": "city", "country": "country", "beta": "beta", "dividend_yield": "dividendYield",
        "forward_pe": "forwardPE", "profit_margin": "profitMargins", "revenue_growth": "revenueGrowth",
        "earnings_growth": "earningsGrowth", "prev_close": "previousClose", "day_change_pct": "regularMarketChangePercent",
        "volume": "volume", "avg_volume": "averageVolume", "officer": "companyOfficers"}.items()}
    offs = d["profile"].pop("officer") or []
    d["profile"]["ceo"] = next((o.get("name") for o in offs if "ceo" in (o.get("title") or "").lower()), None)
    d["_close"] = close
    d["_volume"] = hist["Volume"] if not hist.empty else None

    # quarterly results
    q = None
    try:
        q = t.quarterly_income_stmt
    except Exception:
        pass
    quarters = []
    rev_q, ebitda_q, ni_q, eps_q = (_row(q, "Total Revenue", "Operating Revenue"), _row(q, "EBITDA", "Normalized EBITDA"),
                                    _row(q, "Net Income", "Net Income Common Stockholders"), _row(q, "Diluted EPS", "Basic EPS"))
    if rev_q is not None or ni_q is not None:
        idx = sorted(set((rev_q.index if rev_q is not None else []).tolist()) |
                     set((ni_q.index if ni_q is not None else []).tolist()), reverse=True)[:8]
        for k in idx:
            quarters.append({"period": str(pd.Timestamp(k).date()),
                             "revenue": _num(rev_q.get(k)) if rev_q is not None else None,
                             "ebitda": _num(ebitda_q.get(k)) if ebitda_q is not None else None,
                             "net_profit": _num(ni_q.get(k)) if ni_q is not None else None,
                             "eps": _num(eps_q.get(k)) if eps_q is not None else None})
    d["quarters"] = quarters

    # annual statements
    a = bs = cf = None
    try:
        a, bs, cf = t.income_stmt, t.balance_sheet, t.cashflow
    except Exception:
        pass
    ni_a, rev_a, eps_a = _row(a, "Net Income", "Net Income Common Stockholders"), _row(a, "Total Revenue"), _row(a, "Diluted EPS", "Basic EPS")
    ebitda_a, ebit_a = _row(a, "EBITDA", "Normalized EBITDA"), _row(a, "EBIT", "Operating Income")
    d["profit_cagr_3y"] = _cagr(ni_a)
    d["revenue_cagr_3y"] = _cagr(rev_a)

    d["eps_ttm"] = _num(info.get("trailingEps"))
    if d["eps_ttm"] is None and eps_q is not None and len(eps_q) >= 4:
        d["eps_ttm"] = float(eps_q.tail(4).sum())
    d["ebitda_ttm"] = _num(info.get("ebitda"))
    if d["ebitda_ttm"] is None and ebitda_q is not None and len(ebitda_q) >= 4:
        d["ebitda_ttm"] = float(ebitda_q.tail(4).sum())
    d["shares"] = _num(info.get("sharesOutstanding")) or _num(info.get("impliedSharesOutstanding"))
    if not d["shares"] and _num(info.get("marketCap")) and d["price"]:
        d["shares"] = _num(info.get("marketCap")) / d["price"]
    if not d["shares"] and _num(info.get("netIncomeToCommon")) and d["eps_ttm"]:
        d["shares"] = _num(info.get("netIncomeToCommon")) / d["eps_ttm"]
    if d["shares"]:  # derive missing per-share EPS from net income
        if (eps_a is None or not len(eps_a)) and ni_a is not None:
            eps_a = ni_a / d["shares"]
        for qq in quarters:
            if qq["eps"] is None and qq["net_profit"] is not None:
                qq["eps"] = round(qq["net_profit"] / d["shares"], 2)
    debt, cash = _num(info.get("totalDebt")), _num(info.get("totalCash"))
    d["net_debt"] = (debt or 0) - (cash or 0) if (debt is not None or cash is not None) else None
    fcf_a, ocf_a = _row(cf, "Free Cash Flow"), _row(cf, "Operating Cash Flow")
    d["fcf_ttm"] = _num(info.get("freeCashflow")) or (_num(fcf_a.iloc[-1]) if fcf_a is not None and len(fcf_a) else None)
    ocf = _num(info.get("operatingCashflow")) or (_num(ocf_a.iloc[-1]) if ocf_a is not None and len(ocf_a) else None)
    ni_ttm = _num(info.get("netIncomeToCommon")) or (_num(ni_a.iloc[-1]) if ni_a is not None and len(ni_a) else None)
    d["ocf_to_net_profit"] = ocf / ni_ttm if ocf and ni_ttm and ni_ttm > 0 else None
    d["roe"] = _num(info.get("returnOnEquity"))
    d["operating_margin"] = _num(info.get("operatingMargins"))
    de = _num(info.get("debtToEquity"))
    d["debt_to_equity"] = de / 100 if de is not None else None
    d["pe_ttm"] = _num(info.get("trailingPE"))
    d["pb"] = _num(info.get("priceToBook"))
    d["book_value_ps"] = _num(info.get("bookValue"))
    d["ev_ebitda"] = _num(info.get("enterpriseToEbitda"))

    ta, cl = _row(bs, "Total Assets"), _row(bs, "Current Liabilities")
    d["roce"] = None
    if ebit_a is not None and ta is not None and cl is not None and len(ebit_a) and len(ta) and len(cl):
        ce = _num(ta.iloc[-1]) - (_num(cl.iloc[-1]) or 0)
        if ce and ce > 0:
            d["roce"] = _num(ebit_a.iloc[-1]) / ce

    # own historical multiples (stand-in / complement for peers)
    pes, evs = [], []
    debt_a, cash_a = _row(bs, "Total Debt"), _row(bs, "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")
    if close is not None:
        for when in (eps_a.index if eps_a is not None else []):
            p = _price_on(close, when)
            e = _num(eps_a.get(when))
            if p and e and e > 0:
                pes.append(p / e)
        if ebitda_a is not None and d["shares"]:
            for when in ebitda_a.index:
                p, e = _price_on(close, when), _num(ebitda_a.get(when))
                if p and e and e > 0:
                    nd = (_num(debt_a.get(when)) if debt_a is not None else 0) or 0
                    nd -= (_num(cash_a.get(when)) if cash_a is not None else 0) or 0
                    evs.append((p * d["shares"] + nd) / e)
    d["pe_5y_median"] = _median(pes)
    d["ev_ebitda_hist_median"] = _median(evs)

    # consensus growth
    d["consensus_eps_growth"] = None
    try:
        ge = t.growth_estimates
        if ge is not None and not ge.empty:
            col = "stockTrend" if "stockTrend" in ge.columns else ge.columns[0]
            for k in ("+1y", "0y"):
                if k in ge.index and _num(ge.loc[k, col]) is not None:
                    d["consensus_eps_growth"] = _num(ge.loc[k, col])
                    break
    except Exception:
        pass

    d["analyst"] = {"low": _num(info.get("targetLowPrice")), "mean": _num(info.get("targetMeanPrice")),
                    "high": _num(info.get("targetHighPrice")), "count": info.get("numberOfAnalystOpinions"),
                    "rating": info.get("recommendationKey")}
    d["insider_pct"] = _num(info.get("heldPercentInsiders"))
    d["institution_pct"] = _num(info.get("heldPercentInstitutions"))

    # returns vs benchmark
    bench = "^NSEI" if d["is_india"] else "^GSPC"
    d["benchmark"] = "Nifty 50" if d["is_india"] else "S&P 500"
    d["return_1y"], d["return_3y"] = _ret(close, 365), _ret(close, 365 * 3)
    try:
        bc = yf.Ticker(bench).history(period="5y")["Close"].dropna()
        d["bench_return_1y"], d["bench_return_3y"] = _ret(bc, 365), _ret(bc, 365 * 3)
        d["bench_last"] = float(bc.iloc[-1])
        d["bench_dma_200"] = float(bc.tail(200).mean())
    except Exception:
        d["bench_return_1y"] = d["bench_return_3y"] = d["bench_last"] = d["bench_dma_200"] = None

    d["news"] = _news(t)
    if peers:
        d.update(peer_multiples(peers))
    # 1y daily closes for the chart
    if close is not None:
        c1 = close[close.index >= close.index[-1] - pd.Timedelta(days=365)]
        d["chart"] = [[str(i.date()), round(float(v), 2)] for i, v in c1.items()]
    return d
