"""Runs the paper trader against a fake Alpaca server on this machine."""
import json
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pytest

import make_synthetic
import paper_trade


@pytest.fixture
def broker(monkeypatch, tmp_path):
    make_synthetic.make(tmp_path, years=3, assets=4)
    last = pd.read_csv(tmp_path / "bars.csv")["date"].max()
    model_dir = tmp_path / "models"
    current = model_dir / (last[:4] + "-01-01")
    current.mkdir(parents=True)
    for name in ("regime", "trend", "return"):
        link = "identity" if name == "return" else "logistic"
        (current / f"{name}.model").write_text(f"type linear link {link}\nfeatures 1 strength\nintercept 0\ncoef 0\n")
    state = {"is_open": False, "equity": "100000", "positions": [], "open_orders": [], "sent": [], "fills": {},
             "calendar": [{"date": last, "open": "09:30", "close": "16:00"}]}

    class Handler(BaseHTTPRequestHandler):
        def reply(self, body, code=200):
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/v2/orders:by_client_order_id":
                key = parse_qs(urlsplit(self.path).query)["client_order_id"][0]
                if key not in state["fills"]:
                    return self.reply({"message": "order not found"}, 404)
                return self.reply(state["fills"][key])
            self.reply({"/v2/clock": {"is_open": state["is_open"]}, "/v2/calendar": state["calendar"],
                        "/v2/account": {"equity": state["equity"]}, "/v2/positions": state["positions"],
                        "/v2/orders": state["open_orders"]}[path])

        def do_POST(self):
            order = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if order["client_order_id"] in [o["client_order_id"] for o in state["sent"]]:
                return self.reply({"message": "client_order_id must be unique"}, 422)
            if state.get("reject"):
                return self.reply({"message": "rejected"}, 422)
            state["sent"].append(order)
            self.reply({"status": "accepted"})

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(paper_trade, "PAPER_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("ALPACA_KEY_ID", "k")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "s")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    def run(**kwargs):
        now = datetime.strptime(state["calendar"][-1]["date"], "%Y-%m-%d").replace(hour=18, tzinfo=paper_trade.NEW_YORK)
        return paper_trade.run(tmp_path, model_dir, tmp_path / "state", now=now, **kwargs)

    state["run"] = run
    state["path"] = tmp_path
    state["models"] = model_dir
    yield state
    server.shutdown()
    server.server_close()


def next_session(broker):
    path = broker["path"] / "bars.csv"
    bars = pd.read_csv(path)
    latest = bars[bars.date == bars.date.max()].copy()
    day = (pd.Timestamp(bars.date.max()) + pd.offsets.BDay()).strftime("%Y-%m-%d")
    latest["date"] = day
    pd.concat([bars, latest]).to_csv(path, index=False)
    broker["calendar"].append({"date": day, "open": "09:30", "close": "16:00"})


def fill_orders(broker):
    positions = {p["symbol"]: int(p["qty"]) for p in broker["positions"]}
    for order in broker["sent"]:
        key = order["client_order_id"]
        if key in broker["fills"]:
            continue
        broker["fills"][key] = {**order, "status": "filled", "filled_qty": order["qty"], "filled_avg_price": "123.45"}
        s = order["symbol"]
        positions[s] = positions.get(s, 0) + int(order["qty"]) * (1 if order["side"] == "buy" else -1)
    broker["positions"] = [{"symbol": s, "qty": str(q)} for s, q in positions.items() if q]


def test_only_the_paper_endpoint_is_used():
    assert paper_trade.PAPER_URL == "https://paper-api.alpaca.markets"


def test_dry_run_sends_nothing(broker):
    assert (broker["run"]()["order"] != 0).any()
    assert broker["sent"] == []
    assert not (broker["path"] / "state").exists()


def test_submit_sends_the_plan_once(broker):
    plan = broker["run"](submit=True)
    signed = {o["symbol"]: int(o["qty"]) * (1 if o["side"] == "buy" else -1) for o in broker["sent"]}
    assert signed == {r.symbol: r.order for r in plan.itertuples() if r.order}
    with pytest.raises(SystemExit, match="already attempted"):
        broker["run"](submit=True)  # a second run the same evening is rejected
    assert len(broker["sent"]) == len(signed)


@pytest.mark.parametrize("change, message", [
    ({"is_open": True}, "market is open"),
    ({"open_orders": [{"id": "1"}]}, "already open orders"),
    ({"calendar": [{"date": "2010-12-01", "close": "16:00"}]}, "old data"),
])
def test_refuses_when_unsafe(broker, change, message):
    broker.update(change)
    with pytest.raises(SystemExit, match=message):
        broker["run"](submit=True)
    assert broker["sent"] == []


def test_drawdown_stop_closes_everything(broker):
    state_dir = broker["path"] / "state"
    state_dir.mkdir()
    (state_dir / "peak_equity.json").write_text('{"peak": 100000}')
    broker["equity"] = "75000"
    broker["positions"] = [{"symbol": "SIM0", "qty": "40"}, {"symbol": "SIM1", "qty": "-7"}]
    broker["run"](submit=True)
    assert {(o["symbol"], o["side"], o["qty"]) for o in broker["sent"]} == {("SIM0", "sell", "40"), ("SIM1", "buy", "7")}


def test_never_flips_in_one_order():
    assert paper_trade.split_flip(100, -150) == -100
    assert paper_trade.split_flip(-100, 150) == 100
    assert paper_trade.split_flip(100, -40) == -40
    assert paper_trade.split_flip(0, -40) == -40


@pytest.mark.parametrize("position, message", [
    ({"symbol": "SIM0", "qty": "1.5"}, "Fractional"),
    ({"symbol": "OTHER", "qty": "2"}, "Unmanaged"),
])
def test_rejects_unsupported_positions(broker, position, message):
    broker["positions"] = [position]
    with pytest.raises(SystemExit, match=message):
        broker["run"](submit=True)
    assert broker["sent"] == []


def test_rejects_one_stale_symbol(broker):
    path = broker["path"] / "bars.csv"
    bars = pd.read_csv(path)
    bars = bars[~((bars.symbol == "SIM0") & (bars.date == bars.date.max()))]
    bars.to_csv(path, index=False)
    with pytest.raises(SystemExit, match="old data"):
        broker["run"](submit=True)
    assert broker["sent"] == []


def test_failed_submission_requires_reconciliation(broker):
    broker["reject"] = True
    with pytest.raises(SystemExit, match="Some orders failed"):
        broker["run"](submit=True)
    journal = json.loads((broker["path"] / "state" / "submission.json").read_text())
    assert journal["status"] == "failed"
    assert journal["orders"][0]["status"].startswith("FAILED")
    assert all(o["status"].startswith("SKIPPED") for o in journal["orders"][1:])
    with pytest.raises(SystemExit, match="already attempted"):
        broker["run"](submit=True)


def test_requires_current_models(broker):
    import shutil
    shutil.rmtree(broker["models"])
    with pytest.raises(SystemExit, match="current-year"):
        broker["run"](submit=True)


@pytest.mark.parametrize("equity", ["79000", "80000"])
def test_stop_survives_rebound_until_manual_reset(broker, equity):
    folder = broker["path"] / "state"
    folder.mkdir()
    peak = folder / "peak_equity.json"
    peak.write_text('{"peak": 100000}')
    broker["positions"] = [{"symbol": "SIM0", "qty": "40"}]
    broker["equity"] = equity
    broker["run"](submit=True)
    assert json.loads(peak.read_text())["halted"] is True
    assert [o["qty"] for o in broker["sent"]] == ["40"]
    with pytest.raises(SystemExit, match="flat account"):
        paper_trade.reset_stop(folder)
    fill_orders(broker)
    next_session(broker)
    broker["equity"] = "85000"
    preview = broker["run"]()
    assert not preview.order.any() and not (folder / "fills").exists()
    plan = broker["run"](submit=True)
    assert not plan.order.any() and len(broker["sent"]) == 1
    assert json.loads(peak.read_text())["halted"] is True
    paper_trade.reset_stop(folder)
    assert json.loads(peak.read_text()) == {"peak": 85000, "halted": False}
    assert len(broker["sent"]) == 1
    with pytest.raises(SystemExit, match="already attempted"):
        broker["run"](submit=True)
    next_session(broker)
    assert broker["run"]().order.any()


def test_halt_obeys_config_and_blocks_even_when_orders_are_open(broker, monkeypatch):
    folder = broker["path"] / "state"
    folder.mkdir()
    peak = folder / "peak_equity.json"
    peak.write_text('{"peak": 100000}')
    config = broker["path"] / "limits.cfg"
    config.write_text("dd_hard=0.15\n")
    monkeypatch.setattr(paper_trade, "CONFIG", config)
    broker.update(equity="85000", open_orders=[{"symbol": "SIM0"}])
    with pytest.raises(SystemExit, match="open orders"):
        broker["run"](submit=True)
    assert json.loads(peak.read_text())["halted"] is True
    with pytest.raises(SystemExit, match="no open orders"):
        paper_trade.reset_stop(folder)
    assert broker["sent"] == []


@pytest.mark.parametrize("change", [
    None, {"status": "accepted"}, {"status": "partially_filled", "filled_qty": "1"},
    {"status": "canceled"}, {"status": "rejected"}, {"filled_qty": "0.7"}, {"filled_avg_price": "NaN"},
    {"symbol": "WRONG"}, {"client_order_id": "wrong"}, {"side": "invalid"}, {"qty": "0"},
])
def test_unverified_fill_prevents_new_plan(broker, change):
    broker["run"](submit=True)
    sent = list(broker["sent"])
    fill_orders(broker)
    next_session(broker)
    key = sent[0]["client_order_id"]
    if change is None:
        del broker["fills"][key]
    else:
        broker["fills"][key].update(change)
    journal = broker["path"] / "state" / "submission.json"
    original = journal.read_bytes()
    with pytest.raises(SystemExit, match="verify fill|not fully filled|does not match"):
        broker["run"](submit=True)
    assert broker["sent"] == sent and journal.read_bytes() == original


def test_verified_fills_require_matching_inventory_and_are_archived(broker):
    broker["positions"] = [{"symbol": "SIM0", "qty": "25"}, {"symbol": "SIM2", "qty": "-4"}]
    broker["run"](submit=True)
    folder = broker["path"] / "state"
    batch = json.loads((folder / "submission.json").read_text())
    assert batch["status"] == "submitted" and batch["positions_before"] == {"SIM0": 25, "SIM2": -4}
    fill_orders(broker)
    next_session(broker)
    correct = broker["positions"]
    broker["positions"] = [{"symbol": "SIM0", "qty": "99999"}]
    with pytest.raises(SystemExit, match="disagree"):
        broker["run"](submit=True)
    assert len(broker["sent"]) == len(batch["orders"])
    broker["positions"] = correct
    broker["run"](submit=True)
    archived = json.loads((folder / "fills" / (batch["session"] + ".json")).read_text())
    assert archived["status"] == "reconciled"
    assert archived["positions_after"] == {p["symbol"]: int(p["qty"]) for p in correct}
    assert all(o["filled_avg_price"] == "123.45" for o in archived["orders"])


@pytest.mark.parametrize("status", ["failed", "pending", "complete"])
def test_no_automatic_retry_of_uncertain_or_legacy_batches(broker, status):
    folder = broker["path"] / "state"
    folder.mkdir()
    (folder / "submission.json").write_text(json.dumps({"session": "2009-12-31", "status": status, "orders": []}))
    with pytest.raises(SystemExit, match="manually"):
        broker["run"](submit=True)
    assert broker["sent"] == []
