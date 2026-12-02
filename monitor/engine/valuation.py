"""Pure valuation maths. No network access here, so it can be unit tested.

Implements the stock-valuation method:
  P/E, EV/EBITDA and DCF -> weighted fair value -> 12m bear/base/bull targets,
  verdict, 0-100 score, outlook and confidence. Banks/NBFCs use P/B instead.
"""
from __future__ import annotations

import statistics
from typing import Any

WEIGHTS = {"pe": 0.40, "ev_ebitda": 0.35, "dcf": 0.25, "pb": 0.40}


def _num(x) -> float | None:
    try:
        if x is None:
            return None
        f = float(x)
        if f != f or f in (float("inf"), float("-inf")):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _median(vals):
    vals = [v for v in (_num(v) for v in vals) if v is not None and v > 0]
    return statistics.median(vals) if vals else None


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def market_defaults(is_india: bool) -> tuple[float, float]:
    """(cost of equity, terminal growth)."""
    return (0.12, 0.05) if is_india else (0.09, 0.03)


def base_growth(d: dict) -> tuple[float, str]:
    for key, label in (
        ("consensus_eps_growth", "consensus EPS growth"),
        ("profit_cagr_3y", "3y profit CAGR"),
        ("revenue_cagr_3y", "3y revenue CAGR"),
    ):
        v = _num(d.get(key))
        if v is not None:
            return max(-0.20, min(0.35, v)), label
    return 0.08, "default 8%"


def dcf_value(fcf, g, tg, ke, net_debt, shares, years=10):
    fcf, net_debt, shares = _num(fcf), _num(net_debt) or 0.0, _num(shares)
    if fcf is None or fcf <= 0 or not shares or ke <= tg:
        return None
    pv, cf = 0.0, fcf
    for t in range(1, years + 1):
        gt = g + (tg - g) * (t - 1) / (years - 1)  # linear fade g -> tg
        cf *= 1 + gt
        pv += cf / (1 + ke) ** t
    tv = cf * (1 + tg) / (ke - tg)
    pv += tv / (1 + ke) ** years
    return (pv - net_debt) / shares


def value(d: dict) -> dict[str, Any]:
    """d: flat dict of inputs (see fetch.py). Returns valuation block."""
    ke, tg = market_defaults(bool(d.get("is_india")))
    g, g_src = base_growth(d)
    price = _num(d.get("price"))
    methods: dict[str, dict] = {}
    notes: list[str] = []

    if d.get("is_financial"):
        notes.append("Bank/NBFC: P/B vs peers and ROE used instead of EV/EBITDA and DCF.")
        bvps, roe = _num(d.get("book_value_ps")), _num(d.get("roe"))
        peer_pb = _median(d.get("peer_pb") or [])
        justified = None
        if roe is not None and ke > g:
            justified = max(0.5, min(6.0, (roe - min(g, ke - 0.01)) / (ke - min(g, ke - 0.01))))
        mult = _mean([peer_pb, justified])
        if bvps and bvps > 0 and mult:
            methods["pb"] = {"value": bvps * mult, "multiple": mult,
                             "detail": f"BVPS {bvps:.2f} x P/B {mult:.2f} (peer median {peer_pb and round(peer_pb,2)}, ROE-justified {justified and round(justified,2)})"}
    else:
        eps = _num(d.get("eps_ttm"))
        peer_pe = _median(d.get("peer_pe") or [])
        own_pe = _num(d.get("pe_5y_median"))
        pe_mult = _mean([peer_pe, own_pe])
        if eps is not None and eps > 0 and pe_mult:
            methods["pe"] = {"value": eps * pe_mult, "multiple": pe_mult,
                             "detail": f"EPS {eps:.2f} x P/E {pe_mult:.1f} (peer median {peer_pe and round(peer_pe,1)}, own 5y median {own_pe and round(own_pe,1)})"}
        elif eps is not None and eps <= 0:
            notes.append("P/E method skipped: EPS <= 0.")

        ebitda, shares = _num(d.get("ebitda_ttm")), _num(d.get("shares"))
        net_debt = _num(d.get("net_debt")) or 0.0
        ev_mult = _median(d.get("peer_ev_ebitda") or []) or _num(d.get("ev_ebitda_hist_median"))
        if ebitda and ebitda > 0 and shares and ev_mult:
            src = "peer median" if d.get("peer_ev_ebitda") else "own historical median"
            v = (ebitda * ev_mult - net_debt) / shares
            if v > 0:
                methods["ev_ebitda"] = {"value": v, "multiple": ev_mult,
                                        "detail": f"(EBITDA x {ev_mult:.1f} [{src}] - net debt) / shares"}

        dv = dcf_value(d.get("fcf_ttm"), g, tg, ke, net_debt, shares)
        if dv and dv > 0:
            methods["dcf"] = {"value": dv,
                              "detail": f"10y FCF, growth {g:.1%} fading to {tg:.0%}, ke {ke:.0%}"}
        elif _num(d.get("fcf_ttm")) is not None and _num(d.get("fcf_ttm")) <= 0:
            notes.append("DCF skipped: FCF <= 0.")
        elif dv is not None:
            notes.append("DCF skipped: discounted FCF does not cover net debt (value <= 0).")

    # drop outliers when 3 methods
    used = dict(methods)
    if len(used) == 3:
        med = statistics.median(m["value"] for m in used.values())
        for k in list(used):
            v = used[k]["value"]
            if v > 2.5 * med or v < med / 2.5:
                notes.append(f"{k} dropped as outlier (>2.5x from median).")
                del used[k]
    fair = None
    if used:
        wsum = sum(WEIGHTS[k] for k in used)
        fair = sum(used[k]["value"] * WEIGHTS[k] / wsum for k in used)
        for k in used:
            used[k]["weight"] = round(WEIGHTS[k] / wsum, 3)

    targets = None
    if fair:
        bear_g = g - max(0.10, abs(g) / 2)
        bull_g = g + max(0.08, 0.3 * abs(g))
        targets = {
            "bear": fair * (1 + bear_g) * 0.80,
            "base": fair * (1 + g) * 1.00,
            "bull": fair * (1 + bull_g) * 1.15,
        }

    verdict = None
    if fair and price:
        gap = fair / price - 1
        verdict = "Undervalued" if gap > 0.15 else "Overvalued" if gap < -0.15 else "Fairly valued"

    return {
        "cost_of_equity": ke, "terminal_growth": tg, "growth": g, "growth_source": g_src,
        "methods": methods, "used": list(used), "fair_value": fair, "targets": targets,
        "verdict": verdict, "notes": notes,
    }


def score(d: dict, n_news_pos: int = 0, n_news_neg: int = 0) -> dict[str, Any]:
    parts, flags = {}, []
    roe, roce, om = _num(d.get("roe")), _num(d.get("roce")), _num(d.get("operating_margin"))

    def tier(v, cuts, pts):
        if v is None:
            return 0
        for c, p in zip(cuts, pts):
            if v >= c:
                return p
        return 0

    parts["profitability"] = (tier(roe, [0.20, 0.15, 0.10], [9, 6, 3])
                              + tier(roce, [0.20, 0.15, 0.10], [8, 5, 3])
                              + tier(om, [0.20, 0.12, 0.06], [8, 5, 2]))
    g, _ = base_growth(d)
    parts["growth"] = tier(g, [0.20, 0.12, 0.06, 0.0], [20, 15, 10, 5])

    de, ocf_ni, fcf = _num(d.get("debt_to_equity")), _num(d.get("ocf_to_net_profit")), _num(d.get("fcf_ttm"))
    bs = 0
    if de is not None:
        bs += 8 if de < 0.5 else 5 if de < 1.0 else 2 if de < 2.0 else 0
    if ocf_ni is not None:
        bs += 6 if ocf_ni >= 1.0 else 3 if ocf_ni >= 0.7 else 0
    if fcf is not None and fcf > 0:
        bs += 6
    parts["balance_sheet"] = bs

    price, dma = _num(d.get("price")), _num(d.get("dma_200"))
    r1, b1 = _num(d.get("return_1y")), _num(d.get("bench_return_1y"))
    mo = 0
    if price and dma:
        mo += 7 if price > dma else 0
    if r1 is not None and b1 is not None:
        mo += 8 if r1 > b1 else 4 if r1 > b1 - 0.05 else 0
    parts["momentum"] = mo

    ins, inst = _num(d.get("insider_pct")), _num(d.get("institution_pct"))
    ow = 0
    if ins is not None:
        ow += 5 if ins >= 0.50 else 3 if ins >= 0.30 else 1
    if inst is not None:
        ow += 5 if inst >= 0.20 else 3 if inst >= 0.10 else 1
    parts["ownership"] = ow

    parts["news"] = max(0, min(10, 5 + 2 * n_news_pos - 2 * n_news_neg))

    eps = _num(d.get("eps_ttm"))
    if eps is not None and eps <= 0:
        flags.append("Negative TTM EPS")
    if de is not None and de > 2.0 and not d.get("is_financial"):
        flags.append(f"High debt/equity ({de:.2f})")
    if ocf_ni is not None and ocf_ni < 0.5 and not d.get("is_financial"):
        flags.append(f"Weak cash conversion (OCF/net profit {ocf_ni:.2f})")
    if fcf is not None and fcf < 0 and not d.get("is_financial"):
        flags.append("Negative free cash flow")
    if _num(d.get("pledged_pct")) and _num(d.get("pledged_pct")) > 0.10:
        flags.append("Promoter pledge > 10%")

    total = sum(parts.values()) - min(15, 5 * len(flags))
    total = max(0, min(100, round(total)))
    outlook = "Strong" if total >= 65 else "Weak" if total < 45 else "Neutral"
    return {"score": total, "parts": parts, "red_flags": flags, "outlook": outlook}


def confidence(n_methods: int, n_gaps: int) -> str:
    if n_methods >= 3 and n_gaps <= 4:
        return "High"
    if n_methods >= 2 and n_gaps <= 8:
        return "Medium"
    return "Low"


POS_WORDS = ("beat", "surge", "record", "upgrade", "jump", "rally", "growth", "wins", "win ",
             "order", "profit rises", "raises", "strong", "expands", "approval", "buyback", "outperform")
NEG_WORDS = ("miss", "falls", "fall ", "plunge", "downgrade", "probe", "fine", "penalty", "loss",
             "cut", "weak", "lawsuit", "decline", "slump", "resign", "fraud", "raid", "underperform")


def tag_news(title: str) -> str:
    t = (title or "").lower()
    p = any(w in t for w in POS_WORDS)
    n = any(w in t for w in NEG_WORDS)
    return "positive" if p and not n else "negative" if n and not p else "neutral"
