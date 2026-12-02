# Stock Valuation Monitor

Type a company name → it is validated against Yahoo Finance listings → current price, base (fair) price and 12-month bear/base/bull targets are computed → the company is monitored hourly against that first prediction.

**Live:** https://raw.githack.com/unnamedstreakbreaker/stock-valuation-agent/main/monitor/docs/index.html
(or https://unnamedstreakbreaker.github.io/stock-valuation-agent/ once GitHub Pages is set to *GitHub Actions*)

## How it works
- `engine/fetch.py` – resolves a name/ticker on Yahoo Finance (prefers the NSE listing for Indian companies) and pulls price, statements, ratios, consensus, ownership, news.
- `engine/valuation.py` – P/E (40%), EV/EBITDA (35%), DCF (25%) blend; P/B + ROE for banks/NBFCs; targets, verdict, 0–100 score, confidence.
- `engine/run.py` – `add`, `remove`, `refresh`; keeps the first prediction, daily history and alerts (±5% moves, target crossings, verdict changes) in `docs/data/*.json`.
- `../.github/workflows/monitor.yml` – runs hourly in NSE and US market hours, on owner issues titled `add: <company>` / `remove: <company>`, or manually; commits data and redeploys GitHub Pages.
- `docs/` – static dashboard.

## Add a company
In the dashboard type the name and press **Validate & add** (opens a prefilled issue), or open an issue titled `add: Tata Motors` with optional `peers: TATAMOTORS.NS, M&M.NS` in the body. The bot comments with the result and closes the issue.

Defaults: India cost of equity 12%, terminal growth 5%; US 9% / 3%. Where no peers are given, the company's own historical P/E and EV/EBITDA medians are used and this is listed as a data gap.

_Research output based on stated assumptions, not investment advice._
