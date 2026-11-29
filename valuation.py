"""
Deterministic valuation + scoring on top of the research dataset.

Outputs:
  current price   - market quote found by the agent
  base price      - fair (intrinsic) value today, blended from up to 3 methods
  future price    - 12-month bear / base / bull targets
  score + verdict - 0-100 fundamentals score, valuation verdict, confidence
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median
from typing import Any


@dataclass
class Assumptions:
    cost_of_equity: float = 0.12      # India large/mid-cap default; ~0.09 for US
    terminal_growth: float = 0.05     # India default; ~0.025-0.03 for US
    dcf_years: int = 10
    growth_floor: float = -0.20
    growth_cap: float = 0.35


@dataclass
class Valuation:
    current_price: float | None
    fair_value: float | None
    methods: dict[str, float] = field(default_factory=dict)
    growth_base: float | None = None
    targets: dict[str, float] = field(default_factory=dict)
    upside_pct: dict[str, float] = field(default_factory=dict)
    score: int = 0
    score_breakdown: dict[str, int] = field(default_factory=dict)
    verdict: str = "Insufficient data"
    outlook: str = "Neutral"
    confidence: str = "Low"
    notes: list[str] = field(default_factory=list)


def _g(d: dict | None, *keys: str) -> Any:
    """Safe nested get."""
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


# ---------------------------------------------------------------------------
# Fair value methods
# ---------------------------------------------------------------------------
def _pe_method(data: dict, notes: list[str]) -> float | None:
    eps = _g(data, "fundamentals", "eps_ttm")
    if not eps or eps <= 0:
        notes.append("P/E method skipped: EPS missing or negative.")
        return None
    peer_pes = [p["pe"] for p in data.get("peers", []) if p.get("pe") and 0 < p["pe"] < 150]
    anchors = []
    if peer_pes:
        anchors.append(median(peer_pes))
    hist = _g(data, "fundamentals", "historical_pe_median_5y")
    if hist and 0 < hist < 150:
        anchors.append(hist)
    if not anchors:
        notes.append("P/E method skipped: no peer or historical P/E.")
        return None
    fair_pe = sum(anchors) / len(anchors)
    return eps * fair_pe


def _ev_ebitda_method(data: dict, notes: list[str]) -> float | None:
    f = data.get("fundamentals") or {}
    ebitda, shares = f.get("ebitda_ttm"), f.get("shares_outstanding")
    net_debt = f.get("net_debt") or 0.0
    peer_mults = [p["ev_ebitda"] for p in data.get("peers", [])
                  if p.get("ev_ebitda") and 0 < p["ev_ebitda"] < 80]
    if not (ebitda and ebitda > 0 and shares and peer_mults):
        notes.append("EV/EBITDA method skipped: EBITDA, shares or peer multiples missing.")
        return None
    equity = ebitda * median(peer_mults) - net_debt
    return equity / shares if equity > 0 else None


def _dcf_method(data: dict, g: float, a: Assumptions, notes: list[str]) -> float | None:
    f = data.get("fundamentals") or {}
    fcf, shares = f.get("fcf_ttm"), f.get("shares_outstanding")
    net_debt = f.get("net_debt") or 0.0
    if not (fcf and fcf > 0 and shares):
        notes.append("DCF skipped: free cash flow missing or negative.")
        return None
    r, tg = a.cost_of_equity, a.terminal_growth
    if r <= tg:
        return None
    pv, cf = 0.0, fcf
    for year in range(1, a.dcf_years + 1):
        # growth fades linearly from g to terminal growth
        gy = g + (tg - g) * (year - 1) / max(1, a.dcf_years - 1)
        cf *= 1 + gy
        pv += cf / (1 + r) ** year
    terminal = cf * (1 + tg) / (r - tg) / (1 + r) ** a.dcf_years
    equity = pv + terminal - net_debt
    return equity / shares if equity > 0 else None


def _base_growth(data: dict, a: Assumptions, notes: list[str]) -> float:
    f = data.get("fundamentals") or {}
    for key, label in (("expected_eps_growth_pct", "consensus EPS growth"),
                       ("profit_cagr_3y_pct", "3y profit CAGR"),
                       ("revenue_cagr_3y_pct", "3y revenue CAGR")):
        v = f.get(key)
        if v is not None:
            g = _clamp(v / 100, a.growth_floor, a.growth_cap)
            notes.append(f"Base growth {g:.1%} from {label}.")
            return g
    notes.append("No growth data; assumed 8% base growth.")
    return 0.08


# ---------------------------------------------------------------------------
# Scoring (0-100)
# ---------------------------------------------------------------------------
def _score(data: dict) -> tuple[int, dict[str, int]]:
    f = data.get("fundamentals") or {}
    sh = data.get("shareholding") or {}
    perf = data.get("performance") or {}
    pr = data.get("price") or {}
    s: dict[str, int] = {}

    def band(v, cuts, pts):
        if v is None:
            return pts[len(pts) // 2] // 2  # unknown -> half of the middle score
        for c, p in zip(cuts, pts):
            if v >= c:
                return p
        return 0

    # Profitability (25)
    s["profitability"] = (band(f.get("roe_pct"), [20, 15, 10], [10, 7, 4])
                          + band(f.get("roce_pct"), [20, 15, 10], [10, 7, 4])
                          + band(f.get("operating_margin_pct"), [20, 12, 6], [5, 3, 1]))
    # Growth (20)
    s["growth"] = (band(f.get("revenue_cagr_3y_pct"), [15, 10, 5], [10, 7, 3])
                   + band(f.get("profit_cagr_3y_pct"), [15, 10, 5], [10, 7, 3]))
    # Balance sheet & earnings quality (20)
    de = f.get("debt_to_equity")
    s["balance_sheet"] = ((10 if de is not None and de < 0.3 else 6 if de is not None and de < 1
                           else 2 if de is not None else 4)
                          + band(f.get("ocf_to_net_profit"), [0.9, 0.7, 0.5], [10, 6, 3]))
    # Momentum (15)
    cur, dma = pr.get("current"), pr.get("dma_200")
    mom = 0
    if cur and dma:
        mom += 7 if cur > dma else 2
    else:
        mom += 3
    r1, b1 = perf.get("return_1y_pct"), perf.get("benchmark_return_1y_pct")
    if r1 is not None and b1 is not None:
        mom += 8 if r1 > b1 + 5 else 5 if r1 > b1 - 5 else 1
    else:
        mom += 4
    s["momentum"] = mom
    # Ownership (10)
    own = 5
    if (sh.get("pledged_pct") or 0) > 10:
        own -= 4
    if (sh.get("promoter_change_1y_pct") or 0) < -2:
        own -= 2
    if (sh.get("fii_change_1y_pct") or 0) + (sh.get("dii_change_1y_pct") or 0) > 1:
        own += 3
    s["ownership"] = int(_clamp(own, 0, 10))
    # News sentiment (10)
    news = data.get("recent_news") or []
    pos = sum(n.get("sentiment") == "positive" for n in news)
    neg = sum(n.get("sentiment") == "negative" for n in news)
    s["news"] = int(_clamp(5 + 2 * (pos - neg), 0, 10))
    # Red flags penalty
    s["red_flag_penalty"] = -min(15, 5 * len(data.get("red_flags") or []))
    total = int(_clamp(sum(s.values()), 0, 100))
    return total, s


def _confidence(data: dict, n_methods: int) -> str:
    keys = ["eps_ttm", "pe_ttm", "roe_pct", "debt_to_equity", "ebitda_ttm",
            "shares_outstanding", "fcf_ttm", "profit_cagr_3y_pct"]
    f = data.get("fundamentals") or {}
    filled = sum(f.get(k) is not None for k in keys) / len(keys)
    q = len(data.get("quarterly_results") or [])
    pts = filled * 4 + min(q, 8) / 8 * 2 + n_methods
    return "High" if pts >= 7.5 else "Medium" if pts >= 5 else "Low"


# ---------------------------------------------------------------------------
def value_stock(data: dict, a: Assumptions | None = None) -> Valuation:
    a = a or Assumptions()
    notes: list[str] = []
    cur = _g(data, "price", "current")
    g = _base_growth(data, a, notes)

    methods = {}
    for name, val in (("P/E vs peers & history", _pe_method(data, notes)),
                      ("EV/EBITDA vs peers", _ev_ebitda_method(data, notes)),
                      ("DCF (free cash flow)", _dcf_method(data, g, a, notes))):
        if val:
            methods[name] = round(val, 2)

    v = Valuation(current_price=cur, fair_value=None, methods=methods, growth_base=g, notes=notes)
    v.score, v.score_breakdown = _score(data)
    v.confidence = _confidence(data, len(methods))

    if not methods:
        v.notes.append("No valuation method had enough data.")
        return v

    # Weighted blend; drop a method that is > 2.5x away from the median of three.
    weights = {"P/E vs peers & history": 0.40, "EV/EBITDA vs peers": 0.35,
               "DCF (free cash flow)": 0.25}
    used = dict(methods)
    if len(used) == 3:
        m = median(used.values())
        for k in [k for k, x in used.items() if not (m / 2.5 <= x <= m * 2.5)]:
            v.notes.append(f"{k} was an outlier and was excluded from the blend.")
            used.pop(k)
    wsum = sum(weights[k] for k in used)
    fair = sum(used[k] * weights[k] for k in used) / wsum
    v.fair_value = round(fair, 2)

    # 12-month scenarios: grow fundamentals, then re-rate the multiple.
    scenarios = {
        "bear": (g - max(0.10, abs(g) * 0.5), 0.80),
        "base": (g, 1.00),
        "bull": (g + max(0.08, abs(g) * 0.3), 1.15),
    }
    for k, (gs, mult) in scenarios.items():
        v.targets[k] = round(max(0.0, fair * (1 + gs) * mult), 2)
        if cur:
            v.upside_pct[k] = round((v.targets[k] / cur - 1) * 100, 1)

    if cur:
        gap = fair / cur - 1
        v.verdict = ("Undervalued" if gap > 0.15 else
                     "Overvalued" if gap < -0.15 else "Fairly valued")
    v.outlook = "Strong" if v.score >= 65 else "Weak" if v.score < 45 else "Neutral"
    return v
