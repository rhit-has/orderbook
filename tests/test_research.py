import numpy as np
import pandas as pd
import pytest

import make_synthetic
import train
from common import data_args, qt
from fetch_data import parse_fred, tidy_bars
from validation import deflated_sharpe, overfit_probability, purged_folds, sharpe


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    make_synthetic.make(d, years=6, assets=4)
    qt("features", *data_args(d), "--out", d / "features.csv", "--every", 5)
    bars = pd.read_csv(d / "bars.csv")
    return d, bars, train.add_labels(pd.read_csv(d / "features.csv"), bars)


@pytest.mark.parametrize("name", ["regime", "trend", "return"])
def test_cpp_predictions_match_sklearn(data, tmp_path, name):
    _, _, df = data
    model = train.Fitted(name, df)
    model.save(tmp_path / "m")
    pd.DataFrame(df[model.features]).to_csv(tmp_path / "rows.csv", header=False, index=False)
    cpp = np.array(qt("predict", "--model", tmp_path / "m", "--rows", tmp_path / "rows.csv").split(), float)
    np.testing.assert_allclose(cpp, model.predict(df), atol=1e-9)


def test_labels_by_hand(data):
    _, bars, df = data
    row = df.iloc[len(df) // 2]
    b = bars[bars["symbol"] == row["symbol"]].reset_index(drop=True)
    t = b.index[b["date"] == row["date"]][0]
    side, sigma = np.sign(row["signal"]), row["vol"] * np.sqrt(21 / 252)
    path = [side * np.log(b["close"][t + k] / b["open"][t + 1]) / sigma for k in range(1, 22)]
    hit = next((x for x in path if abs(x) >= 1), path[-1])
    assert row["trend"] == (hit > 0)
    assert row["return"] == pytest.approx(np.clip(path[-1], -4, 4))
    assert row["end_date"] == b["date"][t + 21]


def test_purged_folds_never_overlap():
    start = np.repeat(np.arange(0, 1000, 5), 3)
    end = start + 21
    seen = []
    for tr, te in purged_folds(start, end):
        assert not ((start[tr] <= end[te].max()) & (end[tr] >= start[te].min())).any()
        seen += list(te)
    assert sorted(seen) == list(range(len(start)))


def test_overfitting_statistics():
    rng = np.random.default_rng(0)
    noise = rng.normal(0, 0.01, (2000, 20))
    trials = [sharpe(c) for c in noise.T]
    assert deflated_sharpe(noise[:, np.argmax(trials)], trials) < 0.9  # best of 20 worthless ideas
    skilled = noise.copy()
    skilled[:, 0] += 0.0015
    assert deflated_sharpe(skilled[:, 0], [sharpe(c) for c in skilled.T]) > 0.95
    assert overfit_probability(skilled) < 0.05 < overfit_probability(noise)


def test_download_formats():
    from datetime import datetime

    cols = pd.MultiIndex.from_product([["Open", "High", "Low", "Close", "Volume"], ["AAA", "BBB"]], names=["Price", "Ticker"])
    raw = pd.DataFrame(np.arange(1.0, 21).reshape(2, 10), columns=cols, index=pd.DatetimeIndex(["2026-01-05", "2026-01-06"], name="Date"))
    raw.loc["2026-01-05", ("Close", "BBB")] = np.nan
    midday = tidy_bars(raw, datetime(2026, 1, 6, 12))
    assert midday[["date", "symbol"]].to_numpy().tolist() == [["2026-01-05", "AAA"]]  # today isn't finished
    assert len(tidy_bars(raw, datetime(2026, 1, 6, 17))) == 3
    s = parse_fred("observation_date,BAA10Y\n2026-01-01,.\n2026-01-02,1.75\n2026-01-05,\n", "credit")
    assert s.name == "credit" and s.dropna().tolist() == [1.75]


def test_historical_download_uses_same_date_window_for_prices_and_macro(tmp_path, monkeypatch):
    from curl_cffi import requests
    import fetch_data
    import yfinance

    def prices(symbols, start, end, **kwargs):
        assert (start, end) == ("2023-01-01", "2024-01-01") and kwargs["auto_adjust"]
        cols = pd.MultiIndex.from_product([["Open", "High", "Low", "Close", "Volume"], symbols],
                                          names=["Price", "Ticker"])
        return pd.DataFrame(1.0, columns=cols, index=pd.DatetimeIndex(["2023-01-03"], name="Date"))

    class Response:
        def __init__(self, code):
            self.content = (f"observation_date,{code}\n2022-12-30,1\n2023-01-03,2\n2024-01-01,3\n").encode()

        def raise_for_status(self):
            pass

    monkeypatch.setattr(yfinance, "download", prices)
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: Response(url.split("=")[-1]))
    fetch_data.fetch(tmp_path, "2023-01-01", "2024-01-01")
    assert pd.read_csv(tmp_path / "macro.csv").to_dict("records") == [
        {"date": "2023-01-03", "credit": 2, "curve": 2, "vix": 2}
    ]
    bars = pd.read_csv(tmp_path / "bars.csv")
    assert set(bars.symbol) == set(fetch_data.UNIVERSE)
    assert set(bars.date) == {"2023-01-03"}


@pytest.mark.parametrize("name", ["regime", "trend"])
def test_single_class_models_export(data, tmp_path, name):
    _, _, df = data
    df = df.copy()
    df[name] = True
    model = train.Fitted(name, df)
    model.save(tmp_path / "m")
    df[model.features].head(4).to_csv(tmp_path / "rows", index=False, header=False)
    cpp = np.array(qt("predict", "--model", tmp_path / "m", "--rows", tmp_path / "rows").split(), float)
    np.testing.assert_allclose(cpp, model.predict(df.head(4)), atol=1e-12, rtol=0)


def test_missing_future_bar_removes_label(data):
    d, bars, df = data
    r = df.iloc[100]
    dates = sorted(bars.date.unique())
    missing = dates[int(r.t0) + 5]
    reduced = bars[~((bars.date == missing) & (bars.symbol == r.symbol))]
    features = pd.read_csv(d / "features.csv")
    labeled = train.add_labels(features, reduced)
    assert not ((labeled.date == r.date) & (labeled.symbol == r.symbol)).any()


def test_malformed_cli_and_model(data, tmp_path):
    d, _, _ = data
    with pytest.raises(RuntimeError, match="unknown option"):
        qt("features", *data_args(d), "--typo", "1", "--out", tmp_path / "x")
    (tmp_path / "m").write_text("type linear link bogus\nfeatures 1 x\nintercept 0\ncoef 0\n")
    (tmp_path / "rows").write_text("1\n")
    with pytest.raises(RuntimeError, match="unknown link"):
        qt("predict", "--model", tmp_path / "m", "--rows", tmp_path / "rows")
    (tmp_path / "m").write_text("type linear link identity\nfeatures 1 x\nintercept 0\ncoef 0\n")
    with pytest.raises(RuntimeError, match="cannot open prediction rows"):
        qt("predict", "--model", tmp_path / "m", "--rows", tmp_path / "missing")


def test_degenerate_validation():
    assert np.isnan(deflated_sharpe(np.zeros(100), [0, 0]))
    with pytest.raises(ValueError):
        list(purged_folds([0, 1], [1, 2]))
    with pytest.raises(ValueError):
        overfit_probability(np.zeros((2, 3)))
