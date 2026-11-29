#!/usr/bin/env python3
"""
Stock valuation agent.

  python stock_agent.py "Tata Motors"                  # research + valuation
  python stock_agent.py "Apple" --us                   # US defaults (r=9%, tg=3%)
  python stock_agent.py --from-json reports/x.json     # re-value saved data, no API calls

Needs ANTHROPIC_API_KEY for live research. Not investment advice.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from valuation import Assumptions, Valuation, value_stock


def _fmt(x, cur=""):
    return "n/a" if x is None else f"{cur}{x:,.2f}"


def render_report(data: dict, v: Valuation) -> str:
    c = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}.get(data.get("currency", ""), "")
    pr = data.get("price") or {}
    L: list[str] = []
    L.append(f"# {data.get('company_name')} ({data.get('ticker') or '?'}, {data.get('exchange') or '?'})")
    L.append(f"_Price as of {data.get('as_of_date')} · amounts in {data.get('currency')} {data.get('scale')}_\n")

    L.append("## Price summary")
    L.append("| | Price | vs current |")
    L.append("|---|---:|---:|")
    L.append(f"| **Current price** | {_fmt(v.current_price, c)} | — |")
    fv_up = (f"{(v.fair_value / v.current_price - 1) * 100:+.1f}%"
             if v.fair_value and v.current_price else "n/a")
    L.append(f"| **Base price (fair value today)** | {_fmt(v.fair_value, c)} | {fv_up} |")
    for k in ("bear", "base", "bull"):
        up = v.upside_pct.get(k)
        L.append(f"| 12-month target: {k} | {_fmt(v.targets.get(k), c)} | "
                 f"{'n/a' if up is None else f'{up:+.1f}%'} |")
    at = data.get("analyst_targets") or {}
    if at.get("mean"):
        L.append(f"| Analyst consensus ({int(at.get('count') or 0)} analysts) | "
                 f"{_fmt(at.get('mean'), c)} | "
                 f"{(at['mean'] / v.current_price - 1) * 100:+.1f}% |" if v.current_price else "")
    L.append(f"\n52-week range: {_fmt(pr.get('low_52w'), c)} – {_fmt(pr.get('high_52w'), c)}"
             f" · 200-DMA: {_fmt(pr.get('dma_200'), c)}\n")

    L.append("## Verdict")
    L.append(f"- **Valuation:** {v.verdict}")
    L.append(f"- **Fundamentals outlook:** {v.outlook} (score {v.score}/100)")
    L.append(f"- **Confidence:** {v.confidence}")
    L.append(f"- Base growth assumption: {v.growth_base:.1%}\n" if v.growth_base is not None else "")

    L.append("## How the base price was calculated")
    for m, val in v.methods.items():
        L.append(f"- {m}: {_fmt(val, c)}")
    for n in v.notes:
        L.append(f"- _{n}_")
    L.append("\nScore breakdown: " + ", ".join(f"{k} {s}" for k, s in v.score_breakdown.items()) + "\n")

    q = data.get("quarterly_results") or []
    if q:
        L.append("## Quarterly results")
        L.append("| Quarter | Revenue | EBITDA | Net profit | EPS |")
        L.append("|---|---:|---:|---:|---:|")
        for r in q:
            L.append(f"| {r.get('quarter')} | {_fmt(r.get('revenue'))} | {_fmt(r.get('ebitda'))} | "
                     f"{_fmt(r.get('net_profit'))} | {_fmt(r.get('eps'))} |")
        L.append("")

    f = data.get("fundamentals") or {}
    L.append("## Key ratios")
    for k in ("pe_ttm", "pb", "roe_pct", "roce_pct", "debt_to_equity", "operating_margin_pct",
              "ocf_to_net_profit", "revenue_cagr_3y_pct", "profit_cagr_3y_pct"):
        L.append(f"- {k}: {_fmt(f.get(k))}")
    L.append("")

    for title, key in (("Market conditions", "market_conditions"), ("Positives", "positives"),
                       ("Risks", "risks"), ("Red flags", "red_flags"), ("Data gaps", "data_gaps")):
        items = data.get(key) or []
        if items:
            L.append(f"## {title}")
            L.extend(f"- {i}" for i in items)
            L.append("")
    news = data.get("recent_news") or []
    if news:
        L.append("## Recent news")
        L.extend(f"- [{n.get('sentiment')}] {n.get('date') or ''} {n.get('headline')}" for n in news)
        L.append("")

    L.append("## Sources")
    for s in (data.get("sources") or []) + (data.get("tool_seen_urls") or [])[:10]:
        L.append(f"- [{s.get('title') or s['url']}]({s['url']})")
    L.append("\n---\n_Model output for research only — not investment advice. Targets depend on "
             "the stated assumptions and may be wrong._")
    return "\n".join(x for x in L if x is not None)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("company", nargs="?", help="Company name or ticker")
    ap.add_argument("--from-json", help="Skip research; value a saved dataset")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--us", action="store_true", help="US defaults: cost of equity 9%%, terminal growth 3%%")
    ap.add_argument("--coe", type=float, help="Cost of equity, e.g. 0.12")
    ap.add_argument("--tg", type=float, help="Terminal growth, e.g. 0.05")
    ap.add_argument("--basic-tools", action="store_true",
                    help="Use basic web tool versions (no dynamic filtering)")
    ap.add_argument("--out", default="reports")
    args = ap.parse_args()

    a = Assumptions(cost_of_equity=0.09, terminal_growth=0.03) if args.us else Assumptions()
    if args.coe is not None:
        a.cost_of_equity = args.coe
    if args.tg is not None:
        a.terminal_growth = args.tg

    if args.from_json:
        data = json.loads(Path(args.from_json).read_text())
    elif args.company:
        from research_agent import research_company
        print(f"Researching {args.company} ...")
        data = research_company(args.company, model=args.model, basic_tools=args.basic_tools)
    else:
        ap.error("give a company name or --from-json")

    v = value_stock(data, a)
    report = render_report(data, v)

    out = Path(args.out)
    out.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", data.get("company_name", "company").lower()).strip("-")
    (out / f"{slug}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False))
    (out / f"{slug}.md").write_text(report)
    print(report)
    print(f"\nSaved: {out / (slug + '.md')} and {out / (slug + '.json')}")


if __name__ == "__main__":
    main()
