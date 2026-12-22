"""Simulated markets for testing the pipeline without internet access.

Trends are deliberately built in, and are stronger in calm markets, so the
models have something to find. Good results here show that the code works.
They say nothing about real markets.
"""
from pathlib import Path

import numpy as np
import pandas as pd


def make(data_dir, years=14, assets=8, seed=1, trend=1.0):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2008-01-01", periods=years * 252)
    n = len(dates)
    stressed = np.zeros(n, bool)
    for t in range(1, n):
        stressed[t] = rng.random() < (0.985 if stressed[t - 1] else 0.006)
    market = rng.standard_normal(n)
    rows = []
    for a in range(assets):
        base = rng.uniform(0.06, 0.2) / np.sqrt(252)
        beta = rng.uniform(-0.4, 0.8)
        direction = np.zeros(n)
        d = 1.0
        for t in range(n):
            if rng.random() < 1 / 200:
                d = rng.choice([-1.0, 1.0])
            direction[t] = d
        vol = base * np.where(stressed, 2.2, 1.0)
        shock = beta * market + np.sqrt(1 - beta**2) * rng.standard_normal(n)
        r = vol * (shock + trend * direction * np.where(stressed, 0.0, 0.08))
        close = 100 * np.exp(np.cumsum(r))
        gap = rng.uniform(0, 0.5, n) * r
        open_ = np.r_[100, close[:-1]] * np.exp(gap)
        rows.append(pd.DataFrame({"date": dates.strftime("%Y-%m-%d"), "symbol": f"SIM{a}", "open": open_,
                                  "high": np.maximum(open_, close), "low": np.minimum(open_, close),
                                  "close": close, "volume": 1000000}))
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    pd.concat(rows).sort_values(["date", "symbol"]).to_csv(data_dir / "bars.csv", index=False)
    smooth = pd.Series(stressed.astype(float)).ewm(span=15).mean().to_numpy()
    pd.DataFrame({"date": dates.strftime("%Y-%m-%d"), "credit": 2 + 2 * smooth + rng.normal(0, 0.1, n),
                  "curve": 1 + rng.normal(0, 0.1, n), "vix": 14 + 20 * smooth + rng.normal(0, 1, n)}
                 ).to_csv(data_dir / "macro.csv", index=False)
