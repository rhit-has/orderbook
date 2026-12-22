"""Fit once on completed historical labels and evaluate only the following sessions."""
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from common import CONFIG, data_args, qt
from evaluate import backtest, stats, table
from train import FEATURES, HORIZON, Fitted, add_labels
from validation import sharpe, sharpe_gap_interval


def _fit(data_dir, stage, history, start):
    # The feature engine and the label builder both get only the training prefix.
    # This also excludes observations before the cutoff whose labels would cross it.
    history.to_csv(stage / "bars.csv", index=False)
    if (data_dir / "macro.csv").exists():
        macro = pd.read_csv(data_dir / "macro.csv", dtype=str, keep_default_na=False)
        macro[macro.date < start].to_csv(stage / "macro.csv", index=False)
    qt("features", *data_args(stage), "--out", stage / "features.csv", "--every", 5)
    features = pd.read_csv(stage / "features.csv", dtype={"symbol": str}, keep_default_na=False)
    train = add_labels(features, history.astype({"open": float, "close": float}))
    if train.empty:
        raise ValueError(f"No complete {HORIZON}-session training labels before {start}. Choose a later start.")
    if not (train.end_date < start).all():
        raise RuntimeError("A training label overlaps the holdout.")
    models = stage / "models" / start
    models.mkdir(parents=True)
    for name in FEATURES:
        Fitted(name, train).save(models / f"{name}.model")
    train[["date", "symbol", "end_date"]].to_csv(stage / "training_windows.csv", index=False)
    return train


def _report(data_dir, bars, start, train, runs):
    full, rules = runs["full"].ret, runs["rules"].ret
    simulated = data_dir.name == "demo" or bars.symbol.str.fullmatch(r"SIM\d+").all()
    source = "Simulated prices with built-in trends" if simulated else "Historical prices"
    if (data_dir / "macro.csv").exists():
        macro = pd.read_csv(data_dir / "macro.csv")
        fields = ", ".join(c for c in macro.columns if c != "date")
        macro_note = f"Macro inputs ({fields}) use the publication lag in the configuration."
    else:
        macro_note = "Price-only run. No macro.csv was supplied, so all macro inputs were fixed at zero."
    history = bars[bars.date < start]
    test = bars[bars.date >= start]
    coverage = []
    for symbol, group in bars.groupby("symbol"):
        before = (group.date < start).sum()
        after = len(group) - before
        coverage.append(f"| {symbol} | {group.date.min()} | {group.date.max()} | {before:,} | "
                        f"{after:,} / {len(full):,} |")
    gap = f"Annualized Sharpe difference (full minus rules) was {sharpe(full) - sharpe(rules):+.2f}."
    if len(full) >= 2 * HORIZON:
        lo, hi = sharpe_gap_interval(full, rules, block=HORIZON)
        gap += (f" The paired 95% bootstrap interval was {lo:+.2f} to {hi:+.2f} "
                f"(1,000 resamples of {HORIZON}-session blocks, seed 0).")
    inputs = [data_dir / "bars.csv", data_dir / "macro.csv", CONFIG]
    fingerprints = [f"- {p.name} `{sha256(p.read_bytes()).hexdigest()}`" for p in inputs if p.exists()]
    return f"""# Frozen-model holdout

**{source}.** The requested cutoff was {start}. The evaluation covers {len(full):,} sessions
from {full.index[0]} through {full.index[-1]} with {len(test):,} observed bars.
{macro_note}

## Results after trading and financing costs

{table({"Frozen models": stats(full), "Rules only": stats(rules)})}

{gap}

Both strategies began in cash, made their first decision at the first holdout close and
could first trade at the next open. The rules baseline disabled all three models.
Annualized metrics use 252 sessions and a zero cash rate. The simulation assumes full
fills at the next available open with configured costs. A historical split cannot
eliminate vendor revisions, survivorship bias or bias from repeated strategy selection.

## Training and data coverage

The training input covered {history.date.min()} through {history.date.max()}
({history.date.nunique():,} sessions). The engine sampled features every five sessions.
All {len(train):,} training windows ended by {train.end_date.max()}, strictly before the
cutoff. Each model was fit once and remained fixed throughout the evaluation.
Coverage counts actual bars against the union of observed session dates.

| Symbol | First bar | Last bar | Training bars | Holdout bars / sessions |
|---|---|---|---:|---:|
{chr(10).join(coverage)}

## Reproduction

Use the same input files and cutoff. The following SHA-256 digests identify the inputs.

{chr(10).join(fingerprints)}

The model files are in `frozen/{start}/`. Inspect `training_windows.csv` for label dates,
`decisions.csv` for daily decisions and `runs/full.csv` and `runs/rules.csv` for daily results.
"""


def run(data_dir, out_dir, start):
    """Use one date-stamped model set throughout the holdout, isolated from paper trading."""
    try:
        if date.fromisoformat(start).isoformat() != start:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Holdout start must be a valid date in YYYY-MM-DD format.") from None
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    bars = pd.read_csv(data_dir / "bars.csv", dtype=str, keep_default_na=False)
    if not {"symbol", "date", "open", "close"}.issubset(bars.columns):
        raise ValueError("bars.csv needs date, symbol, open and close columns.")
    history = bars[bars.date < start]
    if history.date.nunique() < 253 + HORIZON:
        raise ValueError(f"Insufficient training history before {start} for feature warmup and complete labels.")
    sessions = pd.Index(sorted(bars.loc[bars.date >= start, "date"].unique()))
    if len(sessions) < 2:
        raise ValueError(f"Need at least two holdout sessions on or after {start}. Choose an earlier start.")
    out_dir.mkdir(parents=True, exist_ok=True)
    # A fresh schedule prevents previous experiments or annual models from taking over mid-test.
    with TemporaryDirectory(dir=out_dir) as temp:
        stage = Path(temp)
        train = _fit(data_dir, stage, history, start)
        runs = {
            "full": backtest(data_dir, stage, "full", start, use_regime=1, use_trend=1, use_return=1),
            "rules": backtest(data_dir, stage, "rules", start, use_regime=0, use_trend=0, use_return=0),
        }
        for name, frame in runs.items():
            if not frame.index.equals(sessions) or not np.isfinite(frame.ret).all() or (frame.ret <= -1).any():
                raise RuntimeError(f"{name} did not complete the holdout with finite returns and positive equity.")
        report = _report(data_dir, bars, start, train, runs)
        (stage / "report.md").write_text(report, encoding="utf-8")
        (stage / "models").rename(stage / "frozen")
        # Keep temporary copies of prices and macro data out of the published results.
        for folder in ("runs", "frozen"):
            for file in (stage / folder).rglob("*"):
                if file.is_file():
                    dest = out_dir / file.relative_to(stage)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    file.replace(dest)
        for name in ("training_windows.csv", "decisions.csv", "report.md"):
            (stage / name).replace(out_dir / name)
    print(f"Holdout {sessions[0]} to {sessions[-1]} with {len(train):,} training rows. "
          f"Full Sharpe {sharpe(runs['full'].ret):.2f}, rules only {sharpe(runs['rules'].ret):.2f}. "
          f"Report saved to {out_dir / 'report.md'}")
    return pd.DataFrame({name: frame.ret for name, frame in runs.items()})
