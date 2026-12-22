"""Backtests every variant after costs and writes report.md and equity.png."""
from itertools import product
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from common import data_args, qt
from validation import deflated_sharpe, overfit_probability, sharpe, sharpe_gap_interval

PERIODS = {"2008 crisis": ("2008-01-01", "2009-06-30"), "2013-19 calm bull": ("2013-01-01", "2019-12-31"),
           "COVID crash": ("2020-02-15", "2020-04-30"), "2022 rate hikes": ("2022-01-01", "2022-12-31")}


def backtest(data_dir, out_dir, name, start, **settings):
    path = Path(out_dir) / "runs" / f"{name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    extra = [x for k, v in settings.items() for x in ("--set", f"{k}={v}")]
    if name == "full":
        extra += ["--log", Path(out_dir) / "decisions.csv"]
    qt("backtest", *data_args(data_dir), "--models", Path(out_dir) / "models", "--start", start, "--out", path, *extra)
    return pd.read_csv(path, index_col="date")


def stats(r):
    growth = (1 + r).cumprod()
    return {"CAGR": max(0.0, growth.iloc[-1]) ** (252 / len(r)) - 1, "Volatility": r.std() * np.sqrt(252), "Sharpe": sharpe(r),
            "Max drawdown": (1 - growth / growth.cummax().clip(lower=1)).max()}


def table(rows):
    df = pd.DataFrame(rows).T
    fmt = df.apply(lambda c: c.map((lambda x: f"{x:.2f}") if c.name == "Sharpe" else (lambda x: f"{x:.1%}")))
    lines = ["| | " + " | ".join(fmt.columns) + " |", "|---" * (len(fmt.columns) + 1) + "|"]
    return "\n".join(lines + [f"| {i} | " + " | ".join(r) + " |" for i, r in zip(fmt.index, fmt.to_numpy())])


def evaluate(data_dir, out_dir, start, label):
    out_dir = Path(out_dir)
    # Every variant tried counts as a trial below. If you experiment with more
    # settings, add them here, or the deflated Sharpe will be too generous.
    trials = {}
    for g, t, r in product((0, 1), repeat=3):
        name = "+".join(n for n, on in (("regime", g), ("trend", t), ("return", r)) if on) or "rules only"
        name = "full" if g and t and r else name
        trials[name] = backtest(data_dir, out_dir, name, start, use_regime=g, use_trend=t, use_return=r)
    for keep in (63, 126, 252):
        trials[f"rules, {keep}d only"] = backtest(data_dir, out_dir, f"rules{keep}", start, use_regime=0, use_trend=0,
                                                 use_return=0, **{f"mom_{k}": int(k == keep) for k in (63, 126, 252)})
    returns = pd.DataFrame({k: v["ret"] for k, v in trials.items()})
    if returns.isna().any().any() or (returns <= -1).any().any():
        raise RuntimeError("A variant stopped early or became insolvent; inspect runs before comparing Sharpe ratios.")
    full, rules = returns["full"], returns["rules only"]

    close = pd.read_csv(Path(data_dir) / "bars.csv").pivot(index="date", columns="symbol", values="close").ffill()
    # Initial investment at the first close, as with the strategy's first decision.
    # Equal-dollar holdings then drift; averaging daily returns would rebalance daily.
    close = close.loc[returns.index]
    eligible = close.columns[close.iloc[0].notna()]
    if not len(eligible):
        raise RuntimeError("No benchmark assets at start")
    wealth = close[eligible].div(close[eligible].iloc[0])
    benchmarks = {"Equal-weight buy & hold": wealth.mean(axis=1).pct_change().fillna(0)}
    if "SPY" in eligible:
        benchmarks["SPY buy & hold"] = wealth["SPY"].pct_change().fillna(0)

    # Cost stress scenarios are not selectable strategy variants.
    cost_runs = {b: backtest(data_dir, out_dir, f"cost{b}", start, slippage_bps=b)["ret"] for b in (0, 3, 10, 20)}
    if any(not r.index.equals(returns.index) or r.isna().any() or (r <= -1).any() for r in cost_runs.values()):
        raise RuntimeError("A cost scenario stopped early or became insolvent")
    dsr = deflated_sharpe(full, [sharpe(returns[c]) for c in returns])
    pbo = overfit_probability(returns)
    lo, hi = sharpe_gap_interval(full, rules)
    verdict = ("The models improved on the simple rules." if lo > 0 else "The models made the simple rules worse." if hi < 0 else
               "The data can't tell whether the models help: the interval includes zero.")
    costs = {f"{b} bps per trade": stats(r) for b, r in cost_runs.items()}
    periods = {k: stats(full.loc[a:b]) for k, (a, b) in PERIODS.items()
               if "SPY" in eligible and len(full.loc[a:b]) > 30}  # meaningless on simulated data
    quality = pd.read_csv(out_dir / "model_quality.csv", index_col=0)

    text = f"""# Strategy report

**Data: {label}.** {returns.index[0]} to {returns.index[-1]}, after trading and financing costs. Every model
prediction uses earlier completed labels; revised vendor data can still introduce bias. Cash earns nothing.
Benchmarks are frictionless buy-and-hold from the first close; strategy fills begin the next open.

![Growth of $1](equity.png)

## Results

{table({k: stats(v) for k, v in {"Full system": full, "Rules only (no models)": rules, **benchmarks}.items()})}

## Is it real?

| Check | Value | How to read it |
|---|---|---|
| Deflated Sharpe | {dsr:.1%} | Estimated probability Sharpe exceeds a multiple-testing benchmark ({returns.shape[1]} variants); assumes independent daily returns and is not proof of an edge. |
| Overfitting probability | {pbo:.1%} | Fraction of symmetric train/test splits with the training winner in the lower half out of sample; diagnostic, not a deployment guarantee. |
| Sharpe gain from the models | {sharpe(full) - sharpe(rules):+.2f} (95% interval {lo:+.2f} to {hi:+.2f}) | {verdict} |

## All variants tried

{table({k: stats(returns[k]) for k in returns})}

## Sensitivity to trading costs

{table(costs)}
"""
    if periods:
        text += f"\n## By period\n\nCAGR is annualized, so short periods look extreme.\n\n{table(periods)}\n"
    text += "\n## Model quality on unseen data\n\nNo skill is 0.5 for regime and trend (AUC) and 0 for return (rank correlation).\n\n"
    text += "| Model | Walk-forward | Purged CV average | Worst to best fold | Valid folds |\n|---|---|---|---|---|\n"
    text += "\n".join(f"| {i} | {q.walk_forward:.3f} | {q.purged_cv:.3f} | {q.cv_low:.3f} to {q.cv_high:.3f} | {int(q.valid_folds)}/{int(q.total_folds)} |" for i, q in quality.iterrows())
    (out_dir / "report.md").write_text(text + "\n", encoding="utf-8")

    fig, (top, bottom) = plt.subplots(2, 1, figsize=(10, 6.5), sharex=True, height_ratios=[3, 1], layout="constrained")
    x = pd.to_datetime(returns.index)
    curves = {"Full system": (full, "#1f5fa8", 2), "Rules only": (rules, "#d9822b", 1.4),
              list(benchmarks)[-1]: (list(benchmarks.values())[-1], "#8a8f98", 1.2)}
    for name, (r, color, width) in curves.items():
        growth = (1 + r).cumprod()
        top.plot(x, growth, color=color, lw=width, label=name)
        bottom.plot(x, growth / growth.cummax().clip(lower=1) - 1, color=color, lw=width)
    top.set_title(f"Growth of $1, after costs ({label})", loc="left")
    top.legend(frameon=False)
    bottom.set_ylabel("Drawdown")
    bottom.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    for ax in (top, bottom):
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(alpha=0.25)
    fig.savefig(out_dir / "equity.png", dpi=130)
    plt.close(fig)
    print(f"Full system Sharpe {sharpe(full):.2f}, rules only {sharpe(rules):.2f}, deflated Sharpe {dsr:.0%}, "
          f"overfitting probability {pbo:.0%}\n{verdict}\nReport: {out_dir / 'report.md'}")
    return returns
