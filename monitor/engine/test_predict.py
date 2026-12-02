import numpy as np, pandas as pd
from engine.predict import forecast, signals, next_trading_days

def _series(seed=0):
    idx = pd.bdate_range("2021-12-01", "2026-12-01")
    r = np.random.default_rng(seed).normal(0.0004, 0.015, len(idx))
    return pd.Series(3000 * np.exp(np.cumsum(r)), idx)

def test_forecast_shape_and_bands():
    f = forecast(_series(), _series(1))
    assert len(f["path"]) == 5 and f["backtest"]["n"] > 30
    for p in f["path"]:
        assert p["low"] < p["pred"] < p["high"] and p["baseline"] == f["last_close"]

def test_skips_weekend_and_holiday():
    d = next_trading_days(pd.Timestamp("2026-12-24"), 3, ["2026-12-25"])
    assert [str(x.date()) for x in d] == ["2026-12-28", "2026-12-29", "2026-12-30"]

def test_signals():
    assert len(signals(_series(), _series(1))) >= 5
