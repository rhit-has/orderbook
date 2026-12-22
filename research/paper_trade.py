"""Places the strategy's orders in an Alpaca PAPER account.

Run once per trading day, after the close. Without submit=True it only prints
what it would do. The address below is Alpaca's paper endpoint and there is
deliberately no setting for the live one.
"""
import csv
import json
import math
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
import os
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from common import CONFIG, data_args, qt
from reconciliation import reconcile

PAPER_URL = "https://paper-api.alpaca.markets"
NEW_YORK = ZoneInfo("America/New_York")


class Alpaca:
    def __init__(self):
        try:
            self.headers = {"APCA-API-KEY-ID": os.environ["ALPACA_KEY_ID"], "APCA-API-SECRET-KEY": os.environ["ALPACA_SECRET_KEY"],
                            "Content-Type": "application/json"}
        except KeyError as e:
            raise SystemExit(f"Set {e.args[0]} first, using the keys from your Alpaca paper account.") from None

    def call(self, method, path, body=None):
        req = urllib.request.Request(PAPER_URL + path, method=method, headers=self.headers,
                                     data=json.dumps(body).encode() if body else None)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Alpaca {method} {path}: {e.code} {e.read().decode()[:300]}") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            raise RuntimeError(f"Alpaca {method} {path}: uncertain response ({type(e).__name__}); reconcile before retrying") from None


def last_finished_session(calendar, now):
    done = [d["date"] for d in calendar
            if datetime.strptime(f"{d['date']} {d['close']}", "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK) <= now]
    return max(done) if done else None


def split_flip(shares, order):
    """A single order can't go from long to short, so close first and open the rest next run."""
    return -shares if shares * (shares + order) < 0 else order


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        json.dump(value, f)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def submit_lock(state_dir, submit):
    if not submit:
        yield
        return
    state_dir.mkdir(parents=True, exist_ok=True)
    lock = state_dir / "submit.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise SystemExit(f"Submission locked: {lock}. Reconcile broker orders before removing a stale lock.") from None
    os.close(fd)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def run(data_dir, models_dir, state_dir, submit=False, now=None):
    state_dir = Path(state_dir)
    with submit_lock(state_dir, submit):
        return _run(data_dir, models_dir, state_dir, submit, now)


def account_equity(api):
    account = api.call("GET", "/v2/account")
    if account.get("trading_blocked") or account.get("account_blocked"):
        raise SystemExit("Alpaca has blocked trading on this account.")
    equity = float(account["equity"])
    if not math.isfinite(equity) or equity <= 0:
        raise SystemExit("Account equity must be positive and finite; manual review required.")
    return equity


def check_previous(api, state_dir, held, persist, session=None):
    journal = state_dir / "submission.json"
    if not journal.exists():
        return
    previous = json.loads(journal.read_text())
    if session is not None and previous["session"] >= session:
        raise SystemExit("Submission already attempted for this session or a later one. Check the journal.")
    verified = reconcile(api, previous, held)
    if persist:
        folder = state_dir / "fills"
        folder.mkdir(exist_ok=True)
        day = datetime.strptime(previous["session"], "%Y-%m-%d").date()
        atomic_json(folder / f"{day}.json", verified)


def reset_stop(state_dir):
    """Manual acknowledgement only. Never send an order or remove a submission journal."""
    state_dir = Path(state_dir)
    with submit_lock(state_dir, True):
        peak_file = state_dir / "peak_equity.json"
        if not peak_file.exists() or json.loads(peak_file.read_text()).get("halted") is not True:
            raise SystemExit("There is no active drawdown stop to reset.")
        api = Alpaca()
        if api.call("GET", "/v2/orders?status=open") or api.call("GET", "/v2/positions"):
            raise SystemExit("Reset requires a flat account with no open orders.")
        check_previous(api, state_dir, {}, persist=True)
        equity = account_equity(api)
        atomic_json(peak_file, {"peak": equity, "halted": False})
        print(f"Stop reset. New peak equity is ${equity:,.2f}. No orders sent.")


def risk_state(state_dir, equity, submit):
    peak_file = state_dir / "peak_equity.json"
    previous = json.loads(peak_file.read_text()) if peak_file.exists() else {"peak": equity}
    peak, halted = float(previous["peak"]), previous.get("halted", False)
    if not math.isfinite(peak) or peak <= 0 or not isinstance(halted, bool):
        raise SystemExit("Invalid saved risk state. Review the account manually.")
    peak = max(peak, equity)
    drawdown = (peak - equity) / peak
    # Read the engine's configured threshold, even when an outstanding fill blocks planning.
    decision = qt("risk", "--config", CONFIG, "--drawdown", drawdown).strip()
    if decision not in {"halt", "active"}:
        raise SystemExit("Unknown risk decision. Check the C++ engine.")
    halted = halted or decision == "halt"
    if submit:
        atomic_json(peak_file, {"peak": peak, "halted": halted})
    return drawdown, halted


def _run(data_dir, models_dir, state_dir, submit, now):
    api, now = Alpaca(), now or datetime.now(NEW_YORK)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(NEW_YORK)
    if api.call("GET", "/v2/clock")["is_open"]:
        raise SystemExit("The market is open. Run this after the close, when today's prices are final.")
    span = urllib.parse.urlencode({"start": (now - timedelta(days=10)).date(), "end": now.date()})
    calendar = api.call("GET", f"/v2/calendar?{span}")
    session = last_finished_session(calendar, now)
    bars = pd.read_csv(Path(data_dir) / "bars.csv", usecols=["date", "symbol"])
    if bars.empty or bars["date"].max() != session or (bars.groupby("symbol")["date"].max() != session).any():
        raise SystemExit(f"Prices are missing or out of date; last session was {session}. Not trading on old data.")
    if submit:
        if session != now.date().isoformat():
            raise SystemExit("Submit only on the session date, after its close.")
        close = next(d["close"] for d in calendar if d["date"] == session)
        finished = datetime.strptime(f"{session} {close}", "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK)
        if now < finished + timedelta(minutes=15):
            raise SystemExit("Wait until 15 minutes after the session close for final daily data.")
    equity = account_equity(api)
    drawdown, halted = risk_state(state_dir, equity, submit)
    if submit:
        if not models_dir:
            raise SystemExit("Submission requires a trained model schedule.")
        models = Path(models_dir)
        if not (models / f"{now.year}-01-01").is_dir():
            raise SystemExit("No current-year model set. Retrain before submitting.")
    journal = state_dir / "submission.json"
    if api.call("GET", "/v2/orders?status=open"):
        raise SystemExit("There are already open orders. Let them fill, or cancel them, before running again.")
    held = {}
    for position in api.call("GET", "/v2/positions"):
        try:
            qty = Decimal(position["qty"])
        except (InvalidOperation, TypeError, KeyError):
            raise SystemExit("Invalid broker position quantity.") from None
        if not qty.is_finite() or qty != qty.to_integral_value() or abs(qty) >= 2**63:
            raise SystemExit("Fractional or invalid positions are unsupported; reconcile positions first.")
        symbol = position["symbol"]
        if symbol in held:
            raise SystemExit("Duplicate broker position.")
        held[symbol] = int(qty)
    strangers = set(held) - set(bars["symbol"])
    if strangers:
        raise SystemExit(f"Unmanaged positions: {sorted(strangers)}. Use a dedicated paper account.")

    check_previous(api, state_dir, held, persist=submit, session=session if submit else None)

    with tempfile.TemporaryDirectory() as tmp:
        positions, out = Path(tmp) / "positions.csv", Path(tmp) / "orders.csv"
        positions.write_text("symbol,shares\n" + "".join(f"{s},{q}\n" for s, q in held.items()))
        qt("signal", *data_args(data_dir), "--models", models_dir, "--out", out, "--equity", equity,
           "--drawdown", drawdown, "--positions", positions)
        plan = pd.read_csv(out)
    if halted:
        # The stop survives a rebound and permits only liquidation.
        plan["weight"] = 0.0
        plan["order"] = -plan["shares"]
    else:
        plan["order"] = [split_flip(s, o) for s, o in zip(plan["shares"], plan["order"])]
    print(f"{session}: equity ${equity:,.2f}, drawdown {drawdown:.1%}")
    print(plan[["symbol", "signal", "weight", "price", "shares", "order"]].round(3).to_string(index=False))
    if halted:
        print("Drawdown stop. Only closing orders allowed. Review fills and run reset-stop once flat.")

    orders = plan[plan["order"] != 0].copy()
    # Reduce existing exposure first (including buy-to-cover), then sells, then buys.
    orders["reducing"] = abs(orders["shares"] + orders["order"]) < abs(orders["shares"])
    orders = orders.sort_values(["reducing", "order"], ascending=[False, True])
    results = []
    if submit:
        batch = {"session": session, "status": "pending", "positions_before": held, "orders": [
            {"symbol": str(o.symbol), "order": int(o.order), "client_order_id": f"qt-{session}-{o.symbol}"}
            for o in orders.itertuples()]}
        atomic_json(journal, batch)
    for o in orders.itertuples():
        status = "dry run"
        if submit and any(r.startswith("FAILED") for r in results):
            status = "SKIPPED: previous order failed; reconcile first"
        elif submit:
            try:
                status = api.call("POST", "/v2/orders", {
                    "symbol": o.symbol, "qty": str(abs(o.order)), "side": "buy" if o.order > 0 else "sell", "type": "market",
                    "time_in_force": "day", "client_order_id": f"qt-{session}-{o.symbol}"})["status"]  # the id blocks duplicates
                if status not in {"accepted", "new", "pending_new", "partially_filled", "filled", "accepted_for_bidding"}:
                    raise RuntimeError(f"unexpected broker status {status}")
            except (RuntimeError, KeyError, TypeError) as e:
                status = f"FAILED: {e}"
        results.append(status)
        print(f"  {'BUY ' if o.order > 0 else 'SELL'} {abs(o.order)} {o.symbol}: {status}")
    if submit:
        log = state_dir / "paper_log.csv"
        new = not log.exists()
        with log.open("a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["date", "equity", "drawdown", "symbol", "order", "price", "status"])
            w.writerow([session, equity, drawdown, "", "", "", "run"])
            for o, status in zip(orders.itertuples(), results):
                w.writerow([session, equity, drawdown, o.symbol, o.order, o.price, status])
    elif len(orders):
        print("Nothing was sent. Add --submit to place these in your paper account.")
    failed = any(r.startswith("FAILED") for r in results)
    if submit:
        batch["status"] = "failed" if failed else "submitted"
        for entry, status in zip(batch["orders"], results):
            entry["status"] = status
        atomic_json(journal, batch)
    if failed:
        raise SystemExit("Some orders failed. Reconcile broker orders and submission journal before retrying.")
    return plan
