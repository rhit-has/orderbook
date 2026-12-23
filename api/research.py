"""Read saved simulations and historical evaluations without running the trading engine."""
import csv
from datetime import date as Day
import math
from pathlib import Path
import re
from statistics import mean, stdev
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()
OUT = Path(__file__).resolve().parents[1] / "out"
_DECISION_FIELDS = ("signal", "vol", "p_high_vol", "p_trend", "pred_return", "risk_scale", "weight")


class RunInfo(BaseModel):
    id: str
    label: str
    kind: Literal["historical", "simulated", "unknown"]
    start: Day
    end: Day


class Metrics(BaseModel):
    """Annualized growth, volatility and Sharpe, plus peak-to-trough loss as a positive fraction."""
    cagr: float
    volatility: float | None
    sharpe: float | None
    max_drawdown: float


class Session(BaseModel):
    """Portfolio values in dollars. Drawdown, gross exposure and turnover are fractions."""
    date: Day
    equity: float
    rules: float
    drawdown: float
    gross: float | None
    turnover: float | None


class Decision(BaseModel):
    """Recorded model outputs and signed share counts for one session."""
    date: Day
    symbol: str
    signal: float | None
    vol: float | None
    p_high_vol: float | None
    p_trend: float | None
    pred_return: float | None
    risk_scale: float | None
    weight: float | None
    shares: int | None
    order: int | None


class Report(RunInfo):
    metrics: Metrics
    baseline: Metrics
    series: list[Session]
    decisions: list[Decision]


def _local(path):
    # Refuse links and junctions at every level, including out/ itself.
    return path.resolve() == path


def _snapshots():
    # Only server-discovered identifiers can select an output directory.
    yield "demo", OUT / "demo"
    yield "real", OUT / "real"
    root = OUT / "holdout"
    try:
        children = sorted(root.iterdir()) if _local(root) and root.is_dir() else []
    except (OSError, RuntimeError):
        return
    for child in children:
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", child.name):
            yield f"holdout-{child.name}", child


def _metadata(key, folder, dates):
    if key == "demo":
        label, kind = "Simulated demo", "simulated"
    elif key == "real":
        label, kind = "Historical walk-forward", "historical"
    else:
        # Holdouts can be generated from either the demo or a historical data directory.
        report = folder / "report.md"
        kind = "unknown"
        if _local(report) and report.is_file():
            with report.open(encoding="utf-8") as f:
                header = f.read(512)
            if "**Simulated prices" in header:
                kind = "simulated"
            elif "**Historical prices" in header:
                kind = "historical"
        prefix = {"simulated": "Simulated holdout", "historical": "Historical holdout", "unknown": "Holdout"}
        label = f"{prefix[kind]} · {folder.name}"
    return {"id": key, "label": label, "kind": kind, "start": dates[0], "end": dates[-1]}


def _number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _quantity(value):
    # The C++ decision log stores signed whole shares. Avoid float rounding.
    try:
        quantity = int(value)
        return quantity if -(2**63) <= quantity < 2**63 else None
    except (TypeError, ValueError):
        return None


def _is_date(value):
    try:
        return Day.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def _read_run(path):
    if not _local(path) or not path.is_file():
        raise ValueError("missing run")
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            day = row["date"]
            equity, ret = _number(row["equity"]), _number(row["ret"])
            if not _is_date(day) or (rows and day <= rows[-1]["date"]):
                raise ValueError("invalid session sequence")
            if equity is None or equity <= 0 or ret is None or ret <= -1:
                raise ValueError("incomplete equity series")
            rows.append({"date": day, "equity": equity, "ret": ret,
                         "gross": _number(row.get("gross")), "turnover": _number(row.get("turnover"))})
    if not rows:
        raise ValueError("empty run")
    return rows


def _load(key, folder):
    full = _read_run(folder / "runs" / "full.csv")
    baseline = "rules.csv" if key.startswith("holdout-") else "rules only.csv"
    rules = _read_run(folder / "runs" / baseline)
    dates = [row["date"] for row in full]
    if dates != [row["date"] for row in rules]:
        raise ValueError("inconsistent sessions")
    return _metadata(key, folder, dates), full, rules


def _metrics(rows):
    # Match research.evaluate.stats. The engine's risk-control peak can reset
    # after a drawdown stop, but performance is measured against the all-time peak.
    returns = [row["ret"] for row in rows]
    growth = peak = 1.0
    worst = 0.0
    for row in rows:
        growth *= 1 + row["ret"]
        if not math.isfinite(growth):
            raise ValueError("invalid cumulative return")
        peak = max(peak, growth)
        row["drawdown"] = 1 - growth / peak
        worst = max(worst, row["drawdown"])
    sd = stdev(returns) if len(returns) > 1 else None
    sharpe = mean(returns) / sd * math.sqrt(252) if sd else sd
    return {"cagr": growth ** (252 / len(returns)) - 1,
            "volatility": _number(sd * math.sqrt(252)) if sd is not None else None,
            "sharpe": _number(sharpe), "max_drawdown": worst}


def _decisions(folder, day):
    path = folder / "decisions.csv"
    if not _local(path) or not path.is_file():
        return []
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("date") == day and row.get("symbol"):
                values = {k: _number(row.get(k)) for k in _DECISION_FIELDS}
                rows.append({"date": day, "symbol": row["symbol"], **values,
                             "shares": _quantity(row.get("shares")), "order": _quantity(row.get("order"))})
    return rows


_READ_ERRORS = (OSError, ValueError, KeyError, csv.Error, OverflowError, RuntimeError)


@router.get("/research", response_model=list[RunInfo])
def snapshots():
    """Discover complete local demo, historical and holdout runs."""
    results = []
    for key, folder in _snapshots():
        try:
            results.append(_load(key, folder)[0])
        except _READ_ERRORS:
            # Another process may still be generating this pair of runs.
            continue
    return sorted(results, key=lambda r: (r["kind"] == "historical", r["start"]), reverse=True)


@router.get("/research/{id}", response_model=Report)
def snapshot(id: str, date: str | None = None):
    """Read a full comparison and one day's decisions. Defaults to the final session."""
    if date is not None and not _is_date(date):
        raise HTTPException(422, "Use a session date in YYYY-MM-DD format.")
    for key, folder in _snapshots():
        if key != id:
            continue
        try:
            meta, full, rules = _load(key, folder)
            metrics, baseline = _metrics(full), _metrics(rules)
            series = [{"date": row["date"], "equity": row["equity"], "rules": other["equity"],
                       "drawdown": row["drawdown"], "gross": row["gross"], "turnover": row["turnover"]}
                      for row, other in zip(full, rules)]
            day = date or meta["end"]
            decisions = _decisions(folder, day) if any(row["date"] == day for row in full) else []
            return {**meta, "series": series, "metrics": metrics, "baseline": baseline, "decisions": decisions}
        except _READ_ERRORS:
            break
    raise HTTPException(404, "Research snapshot unavailable.")
