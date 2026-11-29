#!/usr/bin/env python3
"""
Stock valuation agent.

  python stock_agent.py "Tata Motors"                  # research + valuation
  python stock_agent.py "TCS" "Infosys" "Wipro"        # batch: compare several companies
  python stock_agent.py --file watchlist.txt           # batch from a file (one name per line)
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


def render_summary(rows: list[dict]) -> str:
    """Comparison table for a batch run, ranked by 12-month base-case upside."""
    ok = sorted([r for r in rows if "error" not in r],
                key=lambda r: r["v"].upside_pct.get("base", float("-inf")), reverse=True)
    L = ["# Watchlist comparison", "",
         "| Rank | Company | Current | Base price (fair value) | 12m bear | 12m base | 12m bull | "
         "Base upside | Valuation | Outlook (score) | Confidence |",
         "|---:|---|---:|---:|---:|---:|---:|---:|---|---|---|"]
    for i, r in enumerate(ok, 1):
        v, d = r["v"], r["data"]
        c = {"INR": "₹", "USD": "$"}.get(d.get("currency", ""), "")
        up = v.upside_pct.get("base")
        L.append(f"| {i} | [{d.get('company_name')}]({r['slug']}.md) | {_fmt(v.current_price, c)} | "
                 f"{_fmt(v.fair_value, c)} | {_fmt(v.targets.get('bear'), c)} | "
                 f"{_fmt(v.targets.get('base'), c)} | {_fmt(v.targets.get('bull'), c)} | "
                 f"{'n/a' if up is None else f'{up:+.1f}%'} | {v.verdict} | "
                 f"{v.outlook} ({v.score}) | {v.confidence} |")
    failed = [r for r in rows if "error" in r]
    if failed:
        L += ["", "## Not analysed"] + [f"- {r['company']}: {r['error']}" for r in failed]
    L += ["", "_Ranked by 12-month base-case upside. Research output only — not investment advice._"]
    return "\n".join(L)


def _save(out: Path, data: dict, v: Valuation) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", data.get("company_name", "company").lower()).strip("-")
    (out / f"{slug}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False))
    (out / f"{slug}.md").write_text(render_report(data, v))
    return slug


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("companies", nargs="*", help="One or more company names or tickers")
    ap.add_argument("--file", help="Text file with one company per line (# for comments)")
    ap.add_argument("--from-json", nargs="+", help="Skip research; value saved dataset(s)")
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

    companies = list(args.companies)
    if args.file:
        companies += [ln.strip() for ln in Path(args.file).read_text().splitlines()
                      if ln.strip() and not ln.strip().startswith("#")]
    if not companies and not args.from_json:
        ap.error("give company names, --file, or --from-json")

    out = Path(args.out)
    out.mkdir(exist_ok=True)
    rows: list[dict] = []

    jobs = [("json", p) for p in (args.from_json or [])] + [("web", c) for c in companies]
    for n, (kind, item) in enumerate(jobs, 1):
        print(f"[{n}/{len(jobs)}] {item}")
        try:
            if kind == "json":
                data = json.loads(Path(item).read_text())
            else:
                from research_agent import research_company
                data = research_company(item, model=args.model, basic_tools=args.basic_tools)
            v = value_stock(data, a)
            slug = _save(out, data, v)
            rows.append({"company": item, "data": data, "v": v, "slug": slug})
            if len(jobs) == 1:
                print(render_report(data, v))
        except Exception as e:  # keep going with the rest of the list
            print(f"   failed: {e}")
            rows.append({"company": item, "error": str(e)})

    if len(jobs) > 1:
        summary = render_summary(rows)
        (out / "summary.md").write_text(summary)
        print(summary)
        print(f"\nSaved per-company reports and {out / 'summary.md'}")
    else:
        print(f"\nSaved reports in {out}/")


if __name__ == "__main__":
    main()
