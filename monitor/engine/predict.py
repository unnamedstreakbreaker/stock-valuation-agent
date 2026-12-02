"""5-trading-day price forecast with a baseline and walk-forward backtest.

Model: ridge regression on technical features predicting the 5-day forward log return.
Baseline: naive "no change" (tomorrow ... day 5 = last close), the standard benchmark for prices.
Backtest: walk-forward over the last ~1 year, refitting before every forecast; we report
MAE vs baseline and direction hit rate so the UI can say honestly whether the model adds value.
Pure numpy/pandas so it can be unit tested offline.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

H = 5          # horizon in trading days
TRAIN = 750    # max training rows (~3 years)
LAMBDA = 5.0   # ridge penalty


def features(close: pd.Series, bench: pd.Series | None = None) -> pd.DataFrame:
    lr = np.log(close).diff()
    f = pd.DataFrame(index=close.index)
    f["r1"] = lr
    f["r5"] = np.log(close / close.shift(5))
    f["r20"] = np.log(close / close.shift(20))
    f["r60"] = np.log(close / close.shift(60))
    f["vol20"] = lr.rolling(20).std()
    f["sma20"] = close / close.rolling(20).mean() - 1
    f["sma50"] = close / close.rolling(50).mean() - 1
    up = lr.clip(lower=0).rolling(14).mean()
    dn = (-lr.clip(upper=0)).rolling(14).mean()
    f["rsi"] = (100 - 100 / (1 + up / dn.replace(0, np.nan))) / 100 - 0.5
    if bench is not None:
        b = bench.reindex(close.index).ffill()
        f["rel20"] = f["r20"] - np.log(b / b.shift(20))
    return f


def _fit(X, y, lam=LAMBDA):
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1
    Z = (X - mu) / sd
    ym = y.mean()
    A = Z.T @ Z + lam * np.eye(Z.shape[1])
    w = np.linalg.solve(A, Z.T @ (y - ym))
    return lambda Xn: ((Xn - mu) / sd) @ w + ym, w


def next_trading_days(last: pd.Timestamp, n=H, holidays=()):
    out, d = [], pd.Timestamp(last).normalize()
    hol = {pd.Timestamp(h) for h in holidays}
    while len(out) < n:
        d += pd.Timedelta(days=1)
        if d.weekday() < 5 and d not in hol:
            out.append(d)
    return out


def forecast(close: pd.Series, bench: pd.Series | None = None, holidays=()) -> dict:
    close = close.dropna()
    close = close[~close.index.duplicated()]
    F = features(close, bench)
    y = np.log(close.shift(-H) / close)             # forward 5d log return
    data = F.join(y.rename("y"))
    cols = list(F.columns)
    hist = data.dropna()                             # rows with known target
    live = F.dropna().iloc[[-1]]                     # today's features

    # ---- walk-forward backtest (last ~250 days, a forecast every 5 days) ----
    bt = []
    test_idx = hist.index[-250:][::H]
    for t in test_idx:
        pos = hist.index.get_loc(t)
        # train only on rows whose 5d target was known before t
        train = hist.iloc[max(0, pos - H - TRAIN): max(0, pos - H)]
        if len(train) < 200:
            continue
        pred_fn, _ = _fit(train[cols].values, train["y"].values)
        p = float(pred_fn(hist.loc[[t], cols].values)[0])
        a = float(hist.loc[t, "y"])
        bt.append({"date": str(t.date()), "pred": p, "actual": a})
    stats = None
    if bt:
        p = np.array([b["pred"] for b in bt]); a = np.array([b["actual"] for b in bt])
        mae_m = float(np.mean(np.abs(np.exp(a) - np.exp(p))))
        mae_b = float(np.mean(np.abs(np.exp(a) - 1)))
        nz = a != 0
        stats = {
            "n": len(bt), "from": bt[0]["date"], "to": bt[-1]["date"],
            "mae_model_pct": mae_m, "mae_baseline_pct": mae_b,
            "skill": 1 - mae_m / mae_b if mae_b else None,   # >0 beats baseline
            "direction_hit": float(np.mean(np.sign(p[nz]) == np.sign(a[nz]))) if nz.any() else None,
            "up_share": float(np.mean(a > 0)),               # hit rate of always guessing "up"
        }

    # ---- final fit and forecast ----
    train = hist.iloc[-TRAIN:]
    pred_fn, w = _fit(train[cols].values, train["y"].values)
    R = float(pred_fn(live[cols].values)[0])
    lr = np.log(close).diff().dropna()
    sig = float(lr.ewm(span=30).std().iloc[-1])      # daily vol (EWMA)
    last_c, last_d = float(close.iloc[-1]), close.index[-1]
    days = next_trading_days(last_d, H, holidays)
    path = []
    for k, d in enumerate(days, 1):
        mid = last_c * np.exp(R * k / H)
        band = 1.2816 * sig * np.sqrt(k)               # 80% interval
        path.append({"date": str(d.date()), "pred": mid, "low": mid * np.exp(-band),
                     "high": mid * np.exp(band), "baseline": last_c})
    imp = sorted(zip(cols, np.abs(w)), key=lambda x: -x[1])
    return {
        "as_of": str(last_d.date()), "last_close": last_c, "horizon_days": H,
        "expected_return": float(np.exp(R) - 1), "daily_vol": sig,
        "prob_up": float(0.5 * (1 + _erf(R / (sig * np.sqrt(H) * np.sqrt(2))))) if sig > 0 else None,
        "path": path, "backtest": stats, "backtest_points": bt[-30:],
        "drivers": [{"feature": c, "weight": float(x)} for c, x in imp[:5]],
        "model": f"Ridge regression on {len(cols)} price features, {len(train)} training days",
        "baseline": "Naive: next 5 closes = last close",
    }


def _erf(x):
    from math import erf
    return erf(x)


def signals(close: pd.Series, bench: pd.Series | None = None) -> list[dict]:
    c = float(close.iloc[-1])
    out = []

    def add(name, value, tag, text):
        out.append({"name": name, "value": value, "tag": tag, "text": text})

    for n in (50, 200):
        if len(close) >= n:
            m = float(close.tail(n).mean())
            add(f"{n}-day average", m, "positive" if c > m else "negative",
                f"Price is {abs(c / m - 1):.1%} {'above' if c > m else 'below'} its {n}-day average.")
    lr = np.log(close).diff()
    up = lr.clip(lower=0).rolling(14).mean().iloc[-1]
    dn = (-lr.clip(upper=0)).rolling(14).mean().iloc[-1]
    rsi = 100 - 100 / (1 + up / dn) if dn else 100.0
    add("RSI (14)", float(rsi), "negative" if rsi > 70 else "positive" if rsi < 30 else "neutral",
        "Overbought (>70)" if rsi > 70 else "Oversold (<30)" if rsi < 30 else "Neutral range (30-70)")
    v20 = float(lr.tail(20).std() * np.sqrt(252)); v1y = float(lr.tail(252).std() * np.sqrt(252))
    add("Volatility (20d, annualised)", v20, "negative" if v20 > 1.25 * v1y else "neutral",
        f"{v20:.0%} vs 1-year {v1y:.0%}" + (" - elevated" if v20 > 1.25 * v1y else ""))
    if len(close) > 21:
        m1 = c / float(close.iloc[-22]) - 1
        add("1-month momentum", m1, "positive" if m1 > 0 else "negative", f"{m1:+.1%} over the last month")
    if bench is not None and len(close) > 63:
        b = bench.reindex(close.index).ffill()
        rel = (c / float(close.iloc[-64])) / (float(b.iloc[-1]) / float(b.iloc[-64])) - 1
        add("vs Nifty IT (3 months)", rel, "positive" if rel > 0 else "negative",
            f"{'Outperformed' if rel > 0 else 'Underperformed'} Nifty IT by {abs(rel):.1%}")
    return out
