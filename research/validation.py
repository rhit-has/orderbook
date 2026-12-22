"""Statistics that guard against fooling yourself with a backtest.

Methods from Bailey & Lopez de Prado, "The Deflated Sharpe Ratio" (2014) and
Bailey et al., "The Probability of Backtest Overfitting" (2015).
"""
from itertools import combinations

import numpy as np
from scipy.stats import kurtosis, norm, skew


def sharpe(r):
    """Annualized Sharpe ratio of daily returns, ignoring the cash rate."""
    r = np.asarray(r)
    if len(r) < 2 or not np.isfinite(r).all():
        return float("nan")
    sd = r.std(ddof=1)
    return float(r.mean() / sd * np.sqrt(252)) if sd > 0 else 0.0


def purged_folds(start, end, folds=5, embargo=21):
    """Time-ordered folds that drop training rows whose labels touch the test period.

    start, end: the first and last day index each row's label depends on.
    """
    start, end = np.asarray(start), np.asarray(end)
    if start.ndim != 1 or start.shape != end.shape or (end < start).any() or folds < 2 or embargo < 0:
        raise ValueError("invalid fold inputs")
    unique = np.unique(start)
    if len(unique) < folds:
        raise ValueError("not enough unique dates for purged folds")
    for days in np.array_split(unique, folds):
        test = (start >= days[0]) & (start <= days[-1])
        last = end[test].max()
        train = (end < days[0]) | (start > last + embargo)
        if not train.any():
            raise ValueError("purging leaves no training rows")
        yield np.flatnonzero(train), np.flatnonzero(test)


def deflated_sharpe(returns, trial_sharpes):
    """Probability that the true Sharpe is above what the best of N lucky,
    worthless strategies would show. trial_sharpes: annualized, one per variant tried."""
    r = np.asarray(returns)
    n = len(trial_sharpes)
    if len(r) < 3 or n < 1 or not np.isfinite(r).all() or not np.isfinite(trial_sharpes).all() or r.std(ddof=1) == 0:
        return float("nan")
    sr = r.mean() / r.std(ddof=1)
    spread = np.std(trial_sharpes, ddof=1) / np.sqrt(252) if n > 1 else 0.0
    gamma = 0.5772156649
    lucky = spread * ((1 - gamma) * norm.ppf(1 - 1 / n) + gamma * norm.ppf(1 - 1 / (n * np.e))) if n > 1 else 0.0
    se = np.sqrt(max(1e-12, 1 - skew(r) * sr + (kurtosis(r, fisher=False) - 1) / 4 * sr**2) / (len(r) - 1))
    return float(norm.cdf((sr - lucky) / se))


def overfit_probability(returns, blocks=10):
    """Share of train/test splits where the best variant in training lands in
    the bottom half in testing. returns: days x variants."""
    returns = np.asarray(returns)
    if returns.ndim != 2 or returns.shape[1] < 2 or blocks < 2 or blocks % 2 or len(returns) < 2 * blocks or not np.isfinite(returns).all():
        raise ValueError("PBO requires finite returns for multiple variants and enough days for even blocks")
    parts = np.array_split(returns, blocks)
    bad = []
    for pick in combinations(range(blocks), blocks // 2):
        train = np.concatenate([parts[i] for i in pick])
        test = np.concatenate([parts[i] for i in range(blocks) if i not in pick])
        best = np.argmax([sharpe(c) for c in train.T])
        scores = np.array([sharpe(c) for c in test.T])
        rank = ((scores < scores[best]).sum() + 0.5 * (scores == scores[best]).sum()) / len(scores)
        bad.append(rank <= 0.5)
    return float(np.mean(bad))


def sharpe_gap_interval(a, b, block=21, draws=1000, seed=0):
    """95% interval for Sharpe(a) - Sharpe(b), resampling months to keep autocorrelation."""
    a, b = np.asarray(a), np.asarray(b)
    if a.shape != b.shape or a.ndim != 1 or len(a) < 2 or block < 1 or draws < 1 or not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("invalid paired bootstrap inputs")
    rng = np.random.default_rng(seed)
    n = len(a)
    gaps = []
    for _ in range(draws):
        starts = rng.integers(0, n, n // block + 1)
        i = ((starts[:, None] + np.arange(block)) % n).ravel()[:n]
        gaps.append(sharpe(a[i]) - sharpe(b[i]))
    return tuple(np.percentile(gaps, [2.5, 97.5]))
