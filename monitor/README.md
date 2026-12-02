# NSE Software Stocks – 5-day forecast

Pick an NSE-listed software company from the dropdown (Nifty IT members plus other NSE software firms such as KPIT, Tata Elxsi, LTTS). The page shows:

- **5-day forecast**: predicted close for each of the next 5 trading days, an 80% range, the chance the price ends higher, and a **baseline** (price stays at the last close).
- **Honest skill check**: a walk-forward backtest over the last year compares the model's 5-day error and direction hit rate with the baseline. A live track record scores every saved prediction once its fifth day closes.
- **Profit calculator**: expected profit/loss and range for an amount you enter.
- **Analysis**: trend vs 50/200-day averages, RSI, volatility, momentum, strength vs Nifty IT.
- **History** (1M–5Y chart, returns), **company profile**, **quarterly results**, **fundamental fair value + 12-month targets**, peers and news.

**Live:** https://raw.githack.com/unnamedstreakbreaker/stock-valuation-agent/main/monitor/docs/index.html
(or https://unnamedstreakbreaker.github.io/stock-valuation-agent/ once GitHub Pages is set to *GitHub Actions*)

## How it works
`engine/build.py` runs in GitHub Actions hourly during NSE hours: it pulls NSE quotes, 5 years of history, statements and profile from Yahoo Finance, runs `engine/predict.py` (ridge regression on price features → 5-day log return; naive baseline; walk-forward backtest) and `engine/valuation.py`, then commits JSON to `docs/data/`. `docs/` is a static site.

Add companies by editing `UNIVERSE` in `engine/build.py`.

_Statistical estimates from past prices only. Research output based on stated assumptions, not investment advice._
