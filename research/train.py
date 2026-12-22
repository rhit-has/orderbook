"""Trains the three models once per year, each time using only the past.

  regime  P(the next month is more volatile than the past year)
  trend   P(following the trend hits +1 sigma before -1 sigma within a month)
  return  expected month-ahead return of following the trend, in sigmas

Each set is saved under the date it becomes usable, and the C++ engine picks
the right one for each day.
"""
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

from common import data_args, qt
from validation import purged_folds

HORIZON = 21  # trading days
MIN_YEARS = 3
STATE = ["vol21", "vol63", "vol_ratio", "below_high", "avg_corr", "credit", "credit_chg", "curve", "vix"]
TREND = ["side_mom21", "side_mom63", "side_mom126", "side_mom252", "strength", "side_ma200", "side_breadth",
         "vol_ratio", "below_high", "avg_corr", "credit", "credit_chg", "curve", "vix"]
FEATURES = {"regime": STATE, "trend": TREND, "return": TREND}


def add_labels(rows, bars):
    """Labels start at the next open, because that is the first price we could trade at."""
    close = bars.pivot(index="date", columns="symbol", values="close").sort_index().ffill()
    open_ = bars.pivot(index="date", columns="symbol", values="open").sort_index()
    day = {d: i for i, d in enumerate(close.index)}
    C, O, col = np.log(close.to_numpy()), np.log(open_.reindex_like(close).to_numpy()), {s: i for i, s in enumerate(close.columns)}
    out = []
    for r in rows.itertuples():
        t, s = day[r.date], col[r.symbol]
        if t + HORIZON >= len(C) or not np.isfinite(O[t:t + 1 + HORIZON, s]).all():
            continue
        side, sigma = np.sign(r.signal), r.vol / np.sqrt(252) * np.sqrt(HORIZON)
        if not (np.isfinite(sigma) and sigma > 0 and side != 0 and r.vol_ratio > 0):
            continue
        path = side * (C[t + 1 : t + 1 + HORIZON, s] - O[t + 1, s]) / sigma
        hit = np.flatnonzero(np.abs(path) >= 1)
        outcome = path[hit[0]] if len(hit) else path[-1]
        future_vol = np.diff(C[t : t + 1 + HORIZON, s]).std(ddof=1) * np.sqrt(252)
        out.append((r.Index, t, t + HORIZON, close.index[t + HORIZON], future_vol > r.vol21 / r.vol_ratio, outcome > 0,
                    np.clip(path[-1], -4, 4)))
    lab = pd.DataFrame(out, columns=["i", "t0", "t1", "end_date", "regime", "trend", "return"]).set_index("i")
    return rows.join(lab, how="inner").reset_index(drop=True)


class Fitted:
    """A scikit-learn model plus the plain-text export the C++ engine reads."""

    def __init__(self, name, df):
        self.name, self.features = name, FEATURES[name]
        X, y = df[self.features].to_numpy(), df[name].to_numpy()
        if len(y) == 0 or not np.isfinite(X).all() or not np.isfinite(y).all():
            raise ValueError("training requires finite, nonempty data")
        self.constant = None
        if name != "return" and len(np.unique(y)) == 1:
            self.constant = float((y.sum() + 0.5) / (len(y) + 1))
            return
        if name == "trend":
            self.model = GradientBoostingClassifier(n_estimators=60, max_depth=2, learning_rate=0.05, subsample=0.5,
                                                    min_samples_leaf=max(20, len(df) // 50), random_state=0).fit(X, y.astype(int))
            return
        self.scaler = StandardScaler().fit(X)
        Z = self.scaler.transform(X)
        if name == "regime":
            self.model = LogisticRegression(max_iter=1000).fit(Z, y.astype(int))
        else:
            # Strong shrinkage: monthly returns are nearly all noise.
            self.model = Ridge(alpha=len(df)).fit(Z, y.astype(float))

    def predict(self, df):
        X = df[self.features].to_numpy()
        if self.constant is not None:
            return np.full(len(X), self.constant)
        if self.name == "trend":
            return self.model.predict_proba(X)[:, 1]
        Z = self.scaler.transform(X)
        return self.model.predict_proba(Z)[:, 1] if self.name == "regime" else self.model.predict(Z)

    def save(self, path):
        head = f"features {len(self.features)} {' '.join(self.features)}\n"
        link = "identity" if self.name == "return" else "logistic"
        if self.constant is not None:
            p = self.constant
            text = f"type linear link logistic\n{head}intercept {float(np.log(p / (1 - p)))!r}\ncoef {' '.join(['0'] * len(self.features))}\n"
        elif self.name == "trend":
            p = self.model.init_.class_prior_[1]
            text = f"type trees link {link}\n{head}intercept {float(np.log(p / (1 - p)))!r}\ntrees {len(self.model.estimators_)}\n"
            for (est,) in self.model.estimators_:
                tr = est.tree_
                text += f"nodes {tr.node_count}\n"
                for i in range(tr.node_count):
                    leaf = tr.children_left[i] < 0
                    value = float(tr.value[i, 0, 0]) * self.model.learning_rate
                    text += (f"-1 0 0 0 {value!r}\n" if leaf else
                             f"{tr.feature[i]} {float(tr.threshold[i])!r} {tr.children_left[i]} {tr.children_right[i]} 0\n")
        else:
            coef = np.ravel(self.model.coef_) / self.scaler.scale_
            b = float(np.ravel(self.model.intercept_)[0] - coef @ self.scaler.mean_)
            text = f"type linear link {link}\n{head}intercept {b!r}\ncoef {' '.join(repr(float(c)) for c in coef)}\n"
        Path(path).write_text(text)


def score(name, truth, pred):
    """AUC for classifiers (0.5 = no skill), rank correlation for returns (0 = no skill)."""
    if len(truth) < 2 or len(np.unique(truth)) < 2:
        return float("nan")
    if name == "return":
        return float(spearmanr(truth, pred).statistic) if len(np.unique(pred)) > 1 else float("nan")
    return float(roc_auc_score(truth.astype(int), pred))


def train(data_dir, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Weekly rows: neighbouring days share nearly identical labels.
    qt("features", *data_args(data_dir), "--out", out_dir / "features.csv", "--every", 5)
    bars = pd.read_csv(Path(data_dir) / "bars.csv")
    df = add_labels(pd.read_csv(out_dir / "features.csv"), bars)

    if df.empty:
        raise SystemExit("No complete training labels available.")
    first = int(df["date"].min()[:4]) + MIN_YEARS + 1
    last = int(bars["date"].max()[:4])
    if first > last:
        raise SystemExit(f"Need more than {MIN_YEARS + 2} years of prices to train.")
    # Build a new schedule beside the old one; don't delete usable models if fitting fails.
    import tempfile
    staging = tempfile.TemporaryDirectory(prefix="models-stage-", dir=out_dir)
    model_dir = Path(staging.name)
    preds = []
    for year in range(first, last + 1):
        cutoff = f"{year}-01-01"
        past = df[df["end_date"] < cutoff]  # labels must be fully known by the cutoff
        folder = model_dir / cutoff
        folder.mkdir(parents=True)
        ahead = df[df["date"].str[:4] == str(year)]
        row = ahead[["date", "symbol"]].copy()
        for name in FEATURES:
            m = Fitted(name, past)
            m.save(folder / f"{name}.model")
            if len(ahead):
                row[name] = m.predict(ahead)
        preds.append(row)
    if not preds:
        raise SystemExit(f"Need more than {MIN_YEARS + 2} years of prices to train.")
    pred = pd.concat(preds)

    quality = {}
    for name in FEATURES:
        cv = [score(name, df[name].iloc[te], Fitted(name, df.iloc[tr]).predict(df.iloc[te]))
              for tr, te in purged_folds(df["t0"], df["t1"])]
        finite = [v for v in cv if np.isfinite(v)]
        quality[name] = {"walk_forward": score(name, df.loc[pred.index, name], pred[name]),
                         "purged_cv": float(np.mean(finite)) if finite else np.nan,
                         "cv_low": min(finite, default=np.nan), "cv_high": max(finite, default=np.nan),
                         "valid_folds": len(finite), "total_folds": len(cv)}
    q = pd.DataFrame(quality).T
    q.to_csv(out_dir / "model_quality.csv")
    # A completed schedule replaces the old schedule (rollback on rename failure).
    target, backup = out_dir / "models", out_dir / "models.previous"
    if backup.exists():
        raise RuntimeError(f"Recover or remove interrupted training backup: {backup}")
    if target.exists():
        target.rename(backup)
    try:
        model_dir.rename(target)
    except OSError:
        if backup.exists():
            backup.rename(target)
        raise
    shutil.rmtree(backup, ignore_errors=True)
    staging.cleanup()
    print(f"Trained {last - first + 1} yearly model sets ({first} to {last}) on {len(df)} rows")
    print(q.round(3).to_string())
    return f"{first}-01-01"
