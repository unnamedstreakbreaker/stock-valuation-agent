# Stock Valuation Agent

Give it a company name. The agent researches the company on the live web with Claude's
server-side **web_search** and **web_fetch** tools, then reports:

- **Current price**: the live market quote
- **Base price**: fair value today, a weighted blend of P/E (vs peers & history),
  EV/EBITDA (vs peers) and a 10-year DCF
- **Future price**: 12-month bear / base / bull targets, compared with analyst consensus
- **Verdict**: undervalued, fair or overvalued; a 0-100 fundamentals score; a confidence level;
  positives, risks, red flags and sources

## Batch / watchlist mode

Pass several names, or a `--file` with one per line. Each company gets its own report, plus
`reports/summary.md`, which ranks them all by 12-month base-case upside and shows current price,
fair value, bear/base/bull targets, verdict, score and confidence. If one company fails, the
rest of the list still runs.

## How it works

```
company name
   │
   ▼
research_agent.py   Claude + web_search_20260318 + web_fetch_20260318
                    (dynamic filtering, pause_turn loop) → submit_stock_data (JSON schema)
   │
   ▼
valuation.py        deterministic maths: fair value, scenarios, score, confidence
   │
   ▼
stock_agent.py      Markdown report + saved JSON in reports/
```

The LLM collects and extracts the facts. It never invents the prices. Every number in the
valuation comes from plain Python you can audit and change.

## Setup and run

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...

python stock_agent.py "Tata Motors"                 # Indian defaults: CoE 12%, terminal growth 5%
python stock_agent.py "TCS" "Infosys" "Wipro"       # compare several → reports/summary.md
python stock_agent.py --file watchlist.txt          # your watchlist, one company per line
python stock_agent.py "Microsoft" --us              # US defaults: CoE 9%, terminal growth 3%
python stock_agent.py "HDFC Bank" --model claude-opus-5-5 --coe 0.11
python stock_agent.py --from-json reports/tata-motors.json   # re-value without new API calls
python stock_agent.py --from-json sample_data.json           # offline demo on fictional data
```

`--basic-tools` switches to `web_search_20250305` / `web_fetch_20250910` for platforms
without dynamic filtering (for example Azure-hosted Foundry).

## Tuning

- Method weights: `valuation.py → value_stock()` (P/E 0.40, EV/EBITDA 0.35, DCF 0.25)
- Scenario spreads: the `scenarios` dict (bear = growth −10pts and multiple ×0.8; bull = growth +8pts and multiple ×1.15)
- Scoring bands: `_score()`
- Search and fetch budget: `research_company(max_searches=15, max_fetches=12)`

## Limits

- Banks and NBFCs should be valued on P/B and ROE, not EV/EBITDA or FCF. Add a P/B method before using it for financials.
- Quotes found through search can be delayed or stale. Check `as_of_date`.
- This is a research tool, not investment advice.
