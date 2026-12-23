"""One shared, in-memory SIM0 market. Only the local C++ process matches orders."""
import asyncio
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
import logging
from pathlib import Path
from random import Random
import subprocess
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, TypeAdapter

router = APIRouter(tags=["Simulated market"])
TICK_SECONDS = 1.5
BRIDGE_TIMEOUT = 3.0
HISTORY = 24 * 60
LEVELS = 18
BUILD = Path(__file__).resolve().parents[1] / "build"
Side = Literal["buy", "sell"]


class _BookReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bids: list[tuple[PositiveInt, PositiveInt]]
    asks: list[tuple[PositiveInt, PositiveInt]]
    fills: list[tuple[PositiveInt, PositiveInt, PositiveInt, PositiveInt]]


class _BookError(BaseModel):
    model_config = ConfigDict(extra="forbid")
    error: str


_REPLY = TypeAdapter(_BookReply | _BookError)


def _exchange(process, line):
    process.stdin.write(line + "\n")
    process.stdin.flush()
    # The bridge returns at most 50 levels per side and one fill per resting order.
    reply = process.stdout.readline(64 * 1024)
    if not reply.endswith("\n"):
        raise ValueError("Incomplete or oversized matching engine reply")
    return _REPLY.validate_json(reply, strict=True)


class Amendment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    price: int = Field(ge=1, le=1_000_000, description="Limit price in integer cents")
    quantity: int = Field(ge=1, le=100_000, description="Desired remaining number of whole shares")


class NewOrder(Amendment):
    side: Side


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["pause", "resume", "step", "reset"]


class Acknowledgement(BaseModel):
    ok: Literal[True]


class OrderReceipt(Acknowledgement):
    id: int


class Candle(BaseModel):
    time: int
    open: int
    high: int
    low: int
    close: int
    volume: int


class Trade(BaseModel):
    time: int
    price: int
    quantity: int
    side: Side
    buy_id: int
    sell_id: int


class Order(BaseModel):
    id: int
    time: int
    side: Side
    price: int
    quantity: int
    filled: int = Field(description="Total executed shares, retained after amendments and cancellation")
    remaining: int
    status: Literal["open", "partial", "filled", "canceled"]


class Snapshot(BaseModel):
    symbol: str
    running: bool
    time: int
    version: int
    last: int
    open: int
    high: int
    low: int
    volume: int
    bids: list[tuple[int, int]]
    asks: list[tuple[int, int]]
    candles: list[Candle]
    trades: list[Trade]
    orders: list[Order]


def _history(end: int):
    """Generate a reproducible synthetic chart prefix. The trade tape starts at native fills."""
    rng = Random(844)
    bars = deque(maxlen=HISTORY)
    close = 9830
    # Piecewise trends with mean-reverting noise and occasional volume spikes.
    anchors = [(1440, close), (1240, 10032), (1060, 9860), (830, 10030), (730, 9930),
               (510, 10112), (375, 9980), (310, 10136), (205, 10015), (115, 10175),
               (91, 10122), (65, 10237), (46, 10156), (30, 10290), (20, 10258), (0, 10334)]
    for (left, start), (right, finish) in zip(anchors, anchors[1:]):
        for minutes in range(left, right, -1):
            target = start + (finish - start) * (left - minutes) / (left - right)
            previous = close
            close += round((target - close) / 6 + rng.gauss(0, 6))
            volume = round((1300 + 105 * abs(previous - close)) * rng.lognormvariate(0, 0.37))
            bars.append(dict(time=end - minutes * 60, open=previous, close=close, volume=volume,
                             high=max(previous, close) + rng.randint(1, 7), low=min(previous, close) - rng.randint(1, 7)))
    return bars


def _candles(bars, interval):
    """Aggregate from the newest minute backwards, including the unfinished current bucket."""
    grouped = []
    size = interval * 60
    for bar in reversed(bars):
        bucket = bar["time"] // size * size
        if not grouped or grouped[-1]["time"] != bucket:
            if len(grouped) == 96:
                break
            grouped.append({**bar, "time": bucket})
        else:
            candle = grouped[-1]
            candle["open"] = bar["open"]
            candle["high"] = max(candle["high"], bar["high"])
            candle["low"] = min(candle["low"], bar["low"])
            candle["volume"] += bar["volume"]
    return grouped[::-1]


class Market:
    """Serialize each complete simulation tick or request with its native book mutations."""

    def __init__(self):
        self.lock = Lock()
        # A reusable blocking I/O thread supports timeouts on Windows pipes as well as POSIX.
        self.io = ThreadPoolExecutor(max_workers=1, thread_name_prefix="book-bridge")
        self.process = None
        self.running = False
        self.version = 0
        self.sequence = 0

    @property
    def available(self):
        process = self.process
        return process is not None and process.poll() is None

    def close(self):
        self.running = False
        if self.process is not None:
            process, self.process = self.process, None
            with suppress(OSError):
                process.stdin.close()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdout.close()

    def shutdown(self):
        # An asyncio task cancellation does not interrupt a native command running in a thread.
        with self.lock:
            self.close()
            self.io.shutdown()

    def _require(self):
        if not self.available:
            self.close()
            raise HTTPException(503, "Matching engine offline. Run python run.py build, then reset the simulation.")

    def _command(self, line):
        try:
            result = self.io.submit(_exchange, self.process, line).result(timeout=BRIDGE_TIMEOUT)
        except TimeoutError as exc:
            # Terminate before closing streams to release a blocked read or write.
            # Never replay the command since it may have already matched.
            self.process.kill()
            self.close()
            raise HTTPException(503, "Matching engine timed out. Reset the simulation.") from exc
        except (OSError, ValueError) as exc:
            self.close()
            raise HTTPException(503, "Matching engine stopped or sent an invalid reply. Reset the simulation.") from exc
        if isinstance(result, _BookError):
            raise HTTPException(409, result.error)
        self.bids, self.asks = result.bids, result.asks
        return result.fills

    def _new_id(self):
        # Keep IDs monotonic across resets so a stale cancel cannot touch a newer order.
        self.sequence += 1
        return self.sequence

    def _fills(self, fills, side):
        for buy, sell, price, qty in fills:
            for order_id in (buy, sell):
                if order_id in self.quotes:
                    quote = self.quotes[order_id]
                    quote["remaining"] -= qty
                    if not quote["remaining"]:
                        del self.quotes[order_id]
                elif order_id in self.orders:
                    order = self.orders[order_id]
                    order["filled"] += qty
                    order["remaining"] -= qty
                    order["status"] = "partial" if order["remaining"] else "filled"
                    if not order["remaining"]:
                        self._archive(order_id)
            self.trades.appendleft(dict(time=self.time, buy_id=buy, sell_id=sell, price=price, quantity=qty, side=side))
            bucket = self.time // 60 * 60
            if bucket != self.bars[-1]["time"]:
                self.bars.append(dict(time=bucket, open=price, high=price, low=price, close=price, volume=0))
            bar = self.bars[-1]
            bar.update(close=price, high=max(price, bar["high"]), low=min(price, bar["low"]), volume=bar["volume"] + qty)

    def _archive(self, order_id):
        # Evict by completion time so a long-lived order's final state remains visible.
        self.closed.append(order_id)
        if len(self.closed) > 100:
            del self.orders[self.closed.popleft()]

    def _replenish(self):
        # Cancel stale provider orders only. Every replacement goes through price/time priority.
        needed = {(side, price) for i in range(LEVELS)
                  for side, price in (("buy", self.mark - i - 1), ("sell", self.mark + i))}
        for order_id, quote in list(self.quotes.items()):
            key = quote["side"], quote["price"]
            if key in needed:
                needed.remove(key)
            else:
                self._command(f"cancel {order_id}")
                del self.quotes[order_id]
        for side, price in sorted(needed):
            qty = self.rng.randrange(220, 1600)
            order_id = self._new_id()
            fills = self._command(f"add {order_id} {side} {price} {qty}")
            self.quotes[order_id] = dict(side=side, price=price, remaining=qty)
            self._fills(fills, side)

    def _tick(self):
        self.time += 6
        self.mark = max(100, self.mark + self.rng.choice([-2, -1, -1, 0, 0, 0, 1, 1, 2]))
        self._replenish()
        side, levels = self.rng.choice([("buy", self.asks), ("sell", self.bids)])
        if not levels:
            side, levels = ("buy", self.asks) if self.asks else ("sell", self.bids)
        price, available = levels[0]
        qty = min(available, self.rng.randint(10, 410))
        fills = self._command(f"add {self._new_id()} {side} {price} {qty}")
        self._fills(fills, side)
        self.version += 1

    def reset(self, running=False):
        if not self.available:
            self.close()
            binary = next((p for p in (BUILD / "Release/book_bridge.exe", BUILD / "book_bridge.exe",
                                       BUILD / "book_bridge") if p.is_file()), None)
            if binary:
                try:
                    self.process = subprocess.Popen([str(binary)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                    text=True, encoding="ascii")
                except OSError as exc:
                    raise HTTPException(503, "Cannot start the native matching engine.") from exc
        self._require()
        try:
            self._command("reset")
            self.rng = Random(103)
            self.time = int(datetime(2025, 12, 17, 15, 57, tzinfo=timezone.utc).timestamp())
            self.bars = _history(self.time)
            self.mark = self.bars[-1]["close"]
            self.orders, self.quotes = {}, {}
            self.closed = deque()
            self.trades = deque(maxlen=100)
            for _ in range(29):
                self._tick()
        except HTTPException:
            # A partially seeded market cannot safely accept new orders.
            self.close()
            raise
        self.running = running

    def advance(self):
        with self.lock:
            if self.running:
                try:
                    self._require()
                    self._tick()
                except HTTPException:
                    self.running = False
                    raise

    def control(self, action):
        with self.lock:
            if action == "reset":
                self.reset()
                return
            self._require()
            if action == "step":
                if self.running:
                    raise HTTPException(409, "Pause the simulation before stepping.")
                self._tick()
            else:
                self.running = action == "resume"
                self.version += 1

    def snapshot(self, interval):
        with self.lock:
            self._require()
            return Snapshot(symbol="SIM0", running=self.running, time=self.time, version=self.version,
                            last=self.bars[-1]["close"], open=self.bars[0]["open"],
                            high=max(bar["high"] for bar in self.bars), low=min(bar["low"] for bar in self.bars),
                            volume=sum(bar["volume"] for bar in self.bars), bids=self.bids, asks=self.asks,
                            candles=_candles(self.bars, interval), trades=list(self.trades),
                            orders=list(reversed(self.orders.values())))

    def submit(self, body, order_id=None):
        with self.lock:
            self._require()
            if order_id is None:
                if sum(order["remaining"] > 0 for order in self.orders.values()) >= 50:
                    raise HTTPException(409, "Cancel an open order first. The limit is 50 open orders.")
                order_id = self._new_id()
                fills = self._command(f"add {order_id} {body.side} {body.price} {body.quantity}")
                self.orders[order_id] = dict(id=order_id, time=self.time, side=body.side, price=body.price,
                                             quantity=body.quantity, filled=0, remaining=body.quantity, status="open")
                self._fills(fills, body.side)
            else:
                order = self.orders.get(order_id)
                if order is None:
                    raise HTTPException(404, "Unknown simulator order.")
                if not order["remaining"]:
                    raise HTTPException(409, "Order is already closed.")
                if body is None:
                    self._command(f"cancel {order_id}")
                    order.update(status="canceled", remaining=0)
                    self._archive(order_id)
                else:
                    fills = self._command(f"modify {order_id} {body.price} {body.quantity}")
                    order.update(price=body.price, quantity=order["filled"] + body.quantity, remaining=body.quantity)
                    self._fills(fills, order["side"])
            self.version += 1
            return {"ok": True, "id": order_id}


@asynccontextmanager
async def lifespan(app):
    market = app.state.market = Market()
    try:
        await asyncio.to_thread(market.reset, True)
    except HTTPException as exc:
        logging.warning("%s", exc.detail)

    async def feed():
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                await asyncio.to_thread(market.advance)
            except HTTPException as exc:
                logging.warning("%s", exc.detail)

    task = asyncio.create_task(feed())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await asyncio.to_thread(market.shutdown)


@router.get("/market")
def get_market(request: Request, interval: int = Query(1, description="Candle period in minutes")) -> Snapshot:
    """SIM0 order book, tape, user orders and up to 96 OHLC candles. Prices in cents, UTC epoch seconds."""
    if interval not in (1, 5, 15, 60):
        raise HTTPException(422, "Interval must be 1, 5, 15 or 60 minutes.")
    return request.app.state.market.snapshot(interval)


@router.post("/market/control", response_model=Acknowledgement)
def control_market(request: Request, command: Control):
    """Pause or resume the shared simulation, advance six seconds while paused, or reset to a paused seed."""
    request.app.state.market.control(command.action)
    return {"ok": True}


@router.post("/orders", status_code=201, response_model=OrderReceipt)
def add_order(request: Request, order: NewOrder):
    """Place a limit order in the local simulated book. No broker connection is used."""
    return request.app.state.market.submit(order)


@router.patch("/orders/{order_id}", response_model=OrderReceipt)
def amend_order(request: Request, order_id: int, order: Amendment):
    """Replace an open order's limit and remaining quantity, keeping prior executions."""
    return request.app.state.market.submit(order, order_id)


@router.delete("/orders/{order_id}", response_model=OrderReceipt)
def cancel_order(request: Request, order_id: int):
    """Cancel the unfilled quantity of a user-created simulator order."""
    return request.app.state.market.submit(None, order_id)
