"""Exercise the actual native order book behind the loopback API."""
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from api import market
from api.main import app


def control(client, action):
    response = client.post("/api/market/control", json={"action": action})
    assert response.status_code == 200 and response.json()["ok"]


def snapshot(client, interval=1):
    response = client.get("/api/market", params={"interval": interval})
    assert response.status_code == 200, response.text
    return response.json()


def add(client, side, price, quantity):
    response = client.post("/api/orders", json={"side": side, "price": price, "quantity": quantity})
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
def client(monkeypatch):
    # Prevent the clock from advancing while asserting exact fill prices.
    monkeypatch.setattr(market, "TICK_SECONDS", 3600)
    with TestClient(app) as connection:
        control(connection, "pause")
        yield connection
    assert not app.state.market.available


def test_native_seed_and_candles(client):
    state = snapshot(client)
    assert state["symbol"] == "SIM0" and not state["running"]
    assert state["bids"] == sorted(state["bids"], reverse=True)
    assert state["asks"] == sorted(state["asks"])
    assert min(len(state["bids"]), len(state["asks"])) >= 12
    assert state["bids"][0][0] < state["asks"][0][0]
    assert state["trades"][0]["price"] == state["last"]
    assert state["low"] <= state["last"] <= state["high"]
    for minutes in (1, 5, 15, 60):
        bars = snapshot(client, minutes)["candles"]
        assert 1 <= len(bars) <= 96
        assert bars[-1]["close"] == state["last"]
        assert all(c["low"] <= c["open"] <= c["high"] and c["low"] <= c["close"] <= c["high"]
                   and c["volume"] > 0 and c["time"] % (minutes * 60) == 0 for c in bars)
        assert all(b["time"] - a["time"] == minutes * 60 for a, b in zip(bars, bars[1:]))
    assert client.get("/api/market?interval=4").status_code == 422


def test_controls_step_reset_and_stale_cancel(client):
    before = snapshot(client)
    old = add(client, "buy", 1, 3)
    control(client, "step")
    after = snapshot(client)
    assert after["time"] == before["time"] + 6
    assert after["version"] > before["version"]
    assert after["time"] == after["trades"][0]["time"]
    control(client, "resume")
    assert snapshot(client)["running"]
    assert client.post("/api/market/control", json={"action": "step"}).status_code == 409
    control(client, "reset")
    fresh = snapshot(client)
    assert not fresh["running"] and not fresh["orders"]
    for key in ("time", "bids", "asks", "last", "volume", "candles"):
        assert before[key] == fresh[key]
    current = add(client, "buy", 1, 3)
    assert old != current
    assert client.delete(f"/api/orders/{old}").status_code == 404


def test_sweep_partial_fill_and_reprice(client):
    before = snapshot(client)
    (first, q1), (second, q2), (third, _) = before["asks"][:3]
    buy = add(client, "buy", second, q1 + q2 + 23)
    after = snapshot(client)
    assert after["bids"][0] == [second, 23]
    assert after["orders"][0]["status"] == "partial"
    assert after["volume"] == before["volume"] + q1 + q2
    assert [(t["buy_id"], t["price"], t["quantity"]) for t in after["trades"][:2]] == [
        (buy, second, q2), (buy, first, q1)]
    sell = add(client, "sell", first, 3)
    after = snapshot(client)
    assert after["orders"][0]["id"] == sell and after["orders"][0]["status"] == "filled"
    assert after["orders"][1]["remaining"] == 20
    assert after["trades"][0]["price"] == second  # price of resting bid
    assert after["trades"][0]["side"] == "sell"
    assert client.patch(f"/api/orders/{buy}", json={"price": third, "quantity": 5}).status_code == 200
    order = snapshot(client)["orders"][1]
    assert order["status"] == "filled" and order["remaining"] == 0
    assert order["filled"] == order["quantity"] == q1 + q2 + 3 + 5
    assert client.delete(f"/api/orders/{buy}").status_code == 409


def test_cancel_after_partial_fill_keeps_executed_quantity(client):
    price, available = snapshot(client)["asks"][0]
    buy = add(client, "buy", price, available + 20)
    assert client.patch(f"/api/orders/{buy}", json={"price": price, "quantity": 7}).status_code == 200
    partial = snapshot(client)["orders"][0]
    assert partial["status"] == "partial" and partial["remaining"] == 7
    assert partial["filled"] == available and partial["quantity"] == available + 7
    assert client.delete(f"/api/orders/{buy}").status_code == 200
    canceled = snapshot(client)["orders"][0]
    assert canceled == {**partial, "remaining": 0, "status": "canceled"}


def test_history_keeps_late_fills_and_cancellations(client):
    cancel_id = add(client, "buy", 1, 2)
    fill_id = add(client, "buy", 2, 3)
    closed = [add(client, "buy", 1_000_000, 1) for _ in range(100)]
    assert len(snapshot(client)["orders"]) == 102
    assert client.delete(f"/api/orders/{cancel_id}").status_code == 200
    response = client.patch(f"/api/orders/{fill_id}", json={"price": 1_000_000, "quantity": 3})
    assert response.status_code == 200
    orders = {order["id"]: order for order in snapshot(client)["orders"]}
    assert set(orders) == {cancel_id, fill_id, *closed[2:]}
    assert orders[cancel_id]["status"] == "canceled" and orders[cancel_id]["filled"] == 0
    assert orders[fill_id]["status"] == "filled" and orders[fill_id]["filled"] == 3


def test_invalid_orders_do_not_mutate_native_state(client):
    before = snapshot(client)
    for invalid in ({"side": "short"}, {"price": 0}, {"price": -1}, {"price": 2.5}, {"price": "99"},
                    {"quantity": True}, {"quantity": 0}, {"quantity": 100001}, {"submit": True}):
        body = {"side": "buy", "price": 10, "quantity": 20, **invalid}
        assert client.post("/api/orders", json=body).status_code == 422
    bot = before["trades"][0]["buy_id"]
    assert client.delete(f"/api/orders/{bot}").status_code == 404
    assert client.patch("/api/orders/999", json={"price": 10, "quantity": 1}).status_code == 404
    assert snapshot(client) == before


def test_concurrent_posts_and_cancel(client):
    price, qty = snapshot(client)["bids"][0]
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(lambda _: add(client, "buy", price, 2), range(8)))
    assert len(set(ids)) == 8
    assert snapshot(client)["bids"][0] == [price, qty + 16]
    assert client.delete(f"/api/orders/{ids[0]}").status_code == 200
    state = snapshot(client)
    assert state["bids"][0] == [price, qty + 14]
    assert sum(o["status"] == "canceled" for o in state["orders"]) == 1


def test_offline_engine_fails_closed_and_allows_reset(monkeypatch, tmp_path):
    configured = market.BUILD
    monkeypatch.setattr(market, "BUILD", tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/market").status_code == 503
        assert client.post("/api/orders", json={"side": "buy", "price": 1, "quantity": 1}).status_code == 503
        monkeypatch.setattr(market, "BUILD", configured)
        control(client, "reset")
        assert not snapshot(client)["running"]


@pytest.mark.parametrize(("behavior", "expected"), [
    ("import time; time.sleep(5)", "timed out"),
    ("sys.exit(1)", "stopped"),
    ("print('{}', flush=True)", "invalid reply"),
    ("print('{\"bids\":[],\"asks\":[],\"fills\":[[1]]}', flush=True)", "invalid reply"),
])
def test_worker_failure_requires_reset_and_reaps_process(client, monkeypatch, behavior, expected):
    # Replace the paused worker with a subprocess that fails after accepting a command.
    engine = app.state.market
    with engine.lock:
        engine.close()
        worker = engine.process = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.readline(); " + behavior],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="ascii",
        )
    with monkeypatch.context() as patch:
        if expected == "timed out":
            patch.setattr(market, "BRIDGE_TIMEOUT", 0.25)
        response = client.post("/api/orders", json={"side": "buy", "price": 1, "quantity": 1})
        assert response.status_code == 503 and expected in response.json()["detail"]
    assert worker.poll() is not None
    assert worker.stdin.closed and worker.stdout.closed
    assert client.get("/api/health").json()["engine"] == "offline"
    assert client.get("/api/market").status_code == 503
    control(client, "reset")
    assert snapshot(client)["orders"] == []
