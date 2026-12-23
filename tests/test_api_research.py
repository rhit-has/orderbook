import math
import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import research


@pytest.fixture
def api(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "out"
    monkeypatch.setattr(research, "OUT", root)
    app = FastAPI()
    app.include_router(research.router, prefix="/api")
    with TestClient(app) as client:
        yield client, root


def write_snapshot(folder, source="Historical prices"):
    runs = folder / "runs"
    runs.mkdir(parents=True)
    header = "date,equity,ret,gross,turnover,cost,drawdown,forecast_vol\n"
    (runs / "full.csv").write_text(
        header + "2023-01-03,100,0,0,0,0,0,0.1\n2023-01-04,90,-0.1,1.2,0.3,1,0.1,0.1\n"
        "2023-01-05,99,0.1,0.8,0.2,1,0,0.1\n")
    baseline = "rules.csv" if folder.parent.name == "holdout" else "rules only.csv"
    (runs / baseline).write_text(header + "".join(f"2023-01-0{i},100,0,0,0,0,0,0\n" for i in range(3, 6)))
    (folder / "report.md").write_text(f"# Frozen-model holdout\n\n**{source}.**\n")
    (folder / "decisions.csv").write_text(
        "date,symbol,signal,vol,p_high_vol,p_trend,pred_return,risk_scale,weight,shares,order,ignored\n"
        "2023-01-03,AAA,1,0.12,0.6,0.8,-0.1,1,0.25,0,10,private\n"
        "2023-01-05,BBB,-1,0.25,nan,inf,,0.7,-0.03,10,-12,private\n")


def test_lists_only_matching_snapshots(api):
    client, out = api
    assert client.get("/api/research").json() == []
    write_snapshot(out / "demo")
    write_snapshot(out / "real")
    write_snapshot(out / "holdout" / "2023-01-01")
    write_snapshot(out / "holdout" / "sim-2018", "Simulated prices with built-in trends")
    write_snapshot(out / "holdout" / ".staging")
    write_snapshot(out / "arbitrary")
    listing = {row["id"]: row for row in client.get("/api/research").json()}
    assert {key: row["kind"] for key, row in listing.items()} == {
        "demo": "simulated", "real": "historical",
        "holdout-2023-01-01": "historical", "holdout-sim-2018": "simulated"}
    for key, summary in listing.items():
        assert set(summary) == {"id", "label", "kind", "start", "end"}
        assert summary["start"] == "2023-01-03" and summary["end"] == "2023-01-05"
        assert client.get(f"/api/research/{key}").status_code == 200


def test_series_metrics_and_selected_session(api):
    client, out = api
    write_snapshot(out / "holdout" / "price-only-2023")
    url = "/api/research/holdout-price-only-2023"
    response = client.get(url)
    assert response.status_code == 200
    assert "private" not in response.text
    detail = response.json()
    assert detail["metrics"] == pytest.approx({
        "cagr": 0.99**84 - 1, "volatility": 0.1 * math.sqrt(252), "sharpe": 0, "max_drawdown": 0.1})
    assert detail["baseline"] == {"cagr": 0, "volatility": 0, "sharpe": 0, "max_drawdown": 0}
    assert [s["drawdown"] for s in detail["series"]] == pytest.approx([0, 0.1, 0.01])
    assert detail["series"][-1] == {"date": "2023-01-05", "equity": 99, "rules": 100,
                                     "gross": 0.8, "turnover": 0.2, "drawdown": pytest.approx(0.01)}
    assert detail["decisions"] == [{"date": "2023-01-05", "symbol": "BBB", "signal": -1, "vol": 0.25,
                                    "p_high_vol": None, "p_trend": None, "pred_return": None, "risk_scale": 0.7,
                                    "weight": -0.03, "shares": 10, "order": -12}]
    assert client.get(url, params={"date": "2023-01-03"}).json()["decisions"][0]["symbol"] == "AAA"
    assert client.get(url, params={"date": "2023-01-04"}).json()["decisions"] == []
    assert client.get(url, params={"date": "2023-02-29"}).status_code == 422
    assert client.post(url).status_code == 405


def test_missing_or_inconsistent_outputs(api):
    client, out = api
    write_snapshot(out / "demo")
    decisions = out / "demo/decisions.csv"
    decisions.write_text("date,symbol,shares,order\n2023-01-05,BBB,1.5,-12\n")
    row = client.get("/api/research/demo").json()["decisions"][0]
    assert row["shares"] is None and row["order"] == -12
    decisions.unlink()
    assert client.get("/api/research/demo").json()["decisions"] == []
    (out / "demo/runs/rules only.csv").write_text("date,equity,ret\n2023-01-03,100,0\n")
    assert client.get("/api/research").json() == []
    for key in ("demo", "missing", "holdout-..%5Cdemo", "report.md"):
        response = client.get(f"/api/research/{key}")
        assert response.status_code == 404
        assert str(out) not in response.text


def test_linked_outputs_are_excluded(api):
    client, out = api
    write_snapshot(out / "demo")
    link, target = out / "real", out / "demo"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        # Windows allows directory junctions without the symlink privilege.
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    assert link.samefile(target)
    assert [r["id"] for r in client.get("/api/research").json()] == ["demo"]
    assert client.get("/api/research/real").status_code == 404
