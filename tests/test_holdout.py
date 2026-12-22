import pandas as pd
import pytest

import holdout
import make_synthetic
from train import FEATURES, HORIZON


@pytest.mark.parametrize("start", [None, "", "2023-02-29", "20230101", "2023-1-1"])
def test_holdout_requires_iso_cutoff(tmp_path, start):
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        holdout.run(tmp_path, tmp_path / "out", start)


def test_holdout_needs_both_training_and_test_sessions(tmp_path):
    make_synthetic.make(tmp_path, years=2, assets=1)
    dates = pd.read_csv(tmp_path / "bars.csv").date
    with pytest.raises(ValueError, match="training history"):
        holdout.run(tmp_path, tmp_path / "out", dates.iloc[10])
    with pytest.raises(ValueError, match="two holdout sessions"):
        holdout.run(tmp_path, tmp_path / "out", dates.iloc[-1])


def test_future_prices_and_macro_cannot_change_frozen_models(tmp_path):
    data, out = tmp_path / "data", tmp_path / "holdout"
    make_synthetic.make(data, years=4, assets=2)
    bars = pd.read_csv(data / "bars.csv", dtype=str)
    macro = pd.read_csv(data / "macro.csv", dtype=str)
    sessions = sorted(bars.date.unique())
    # A sampled training row has a label that ends exactly on the cutoff.
    start = sessions[700 + HORIZON]
    paper = out / "models" / "2008-01-01"
    paper.mkdir(parents=True)
    (paper / "regime.model").write_text("paper schedule must stay untouched")
    baseline = holdout.run(data, out, start)
    assert baseline.index.tolist() == sessions[700 + HORIZON:]
    assert list(baseline.columns) == ["full", "rules"]
    assert (baseline.iloc[0] == 0).all()
    assert (baseline.full != baseline.rules).any()
    windows = pd.read_csv(out / "training_windows.csv")
    assert windows.end_date.max() == sessions[695 + HORIZON]
    assert not (windows.date == sessions[700]).any()
    assert pd.read_csv(out / "decisions.csv").date.min() >= start
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "Simulated" in report and start in report and "Rules only" in report
    assert "SIM0" in report and "SIM1" in report

    def models():
        return {name: (out / "frozen" / start / f"{name}.model").read_bytes() for name in FEATURES}

    original = models()
    prices = ["open", "high", "low", "close"]
    mask = bars.date >= start
    bars.loc[mask, prices] = (bars.loc[mask, prices].astype(float) * 1.1).astype(str)
    bars.to_csv(data / "bars.csv", index=False)
    macro.loc[macro.date >= start, "vix"] = "99"
    macro.to_csv(data / "macro.csv", index=False)
    changed = holdout.run(data, out, start)
    assert not changed.equals(baseline)
    assert models() == original
    assert (paper / "regime.model").read_text() == "paper schedule must stay untouched"
