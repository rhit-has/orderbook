# Orderbook dashboard · v1.1

Trade a simulated equity called **SIM0** against the [C++ order book](../src/OrderBook.cpp). The dashboard also lets you explore saved strategy runs. It has no broker connection and needs no API keys.

## Start locally

Follow the [Python and C++ setup](../README.md#get-started), install Node.js 22.12 or newer with npm, and run this command from the repository root with your Python environment active.

```bash
python run.py dashboard
```

Open [the dashboard](http://127.0.0.1:8000/) after the build finishes. Use `--port 8080` to change the port. Press Ctrl+C to stop the server. For the API alone, run `python run.py api` without Node.js.

If Orderbook is already running, repeating the command prints its link and keeps the current session. To load code changes, stop the original server with Ctrl+C before restarting. If a different application occupies port 8000, run `python run.py dashboard --port 8001` and open [the second port](http://127.0.0.1:8001/). Each server has its own simulated orders.

**Keep the server on localhost with one FastAPI worker.** All tabs share one in-memory market and one native matching process. Restarting the server clears the session. The app blocks cross-origin browser writes but has no user authentication.

## Try a fill

1. **Pause** the automatic feed. Your own orders still match immediately. **Step forward** advances six simulated seconds. **Resume** restarts the feed.
2. Select **Buy** and click **Bid** to enter the highest waiting buy price. Submit 10 shares. The new order joins the queue at that price.
3. In **Open orders**, edit the order. Click **Ask** to change the limit to the lowest available sell price. Then select **Update order**.
4. Check **Recent trades** for fills and **Order history** for the remaining shares. If the seller offered fewer than 10, the unfilled balance stays open. You can cancel it or edit the remaining quantity.

Orders fill at the resting price. At the same price, earlier orders fill first. Reducing the remaining quantity keeps your place. Increasing it or changing price puts the order at the back of its new queue.

Select a chart interval or switch between candles and a line. The initial price history is synthetic. New fills update prices and volume. In the book, **Size** is the share count at a price or group and **Total** sums shares from the best price outward. **Reset simulation** restores the seeded market and pauses it for every tab. Saved research stays intact.

## Explore research

Run `python run.py demo` before launching the dashboard to generate a simulated comparison. Open [Research](http://127.0.0.1:8000/#research) to compare portfolio value and drawdown with and without models. Select a session on the chart to inspect its decisions.

Research reads completed pairs of runs from `out/demo/`, `out/real/` and `out/holdout/<cutoff>/`. These daily backtests use opening prices independently of SIM0.

## Local API

Open [interactive API docs](http://127.0.0.1:8000/docs) or [the OpenAPI schema](http://127.0.0.1:8000/openapi.json). The ticket uses dollars. The market API takes **integer cents** and **whole shares**. Timestamps are simulated Unix seconds in UTC.

| Request | Purpose or example JSON body |
| --- | --- |
| `GET /api/health` | Check the engine, simulation mode and clock status. |
| `GET /api/market?interval=5` | Read bids, asks, orders, trades and up to 96 candles. Intervals are 1, 5, 15 or 60 minutes. |
| `POST /api/market/control` | Send `{"action":"pause"}` to pause. Other actions are `resume`, `step` and `reset`. Pause before stepping. |
| `POST /api/orders` | `{"side":"buy","price":10050,"quantity":10}` buys up to 10 shares at $100.50 or less. Use the returned `id` below. |
| `PATCH /api/orders/{id}` | `{"price":10060,"quantity":5}` sets the new limit and desired remaining shares. |
| `DELETE /api/orders/{id}` | Cancel the remaining shares. |
| `GET /api/research` | List available runs and their IDs. |
| `GET /api/research/{id}?date=YYYY-MM-DD` | Read performance and decisions. Omit the date for the last session. |

The simulator accepts prices from 1 to 1,000,000 cents and sizes from 1 to 100,000 shares. It permits 50 open user orders and returns up to 50 price levels per side. The market snapshot keeps the latest 100 trades and 100 closed user orders. An order's `filled` count survives amendments and cancellations. Canceling sets `remaining` to zero.

The terminal polls for snapshots about every 1.2 seconds. If the engine goes offline, check that `python run.py build` succeeds and use **Reset engine**. A reset discards the previous session. An unconfirmed order may have matched before a connection failure, so check order history before retrying.

For frontend development, start `python run.py api` on the default port. In another terminal run `npm --prefix frontend ci` and `npm --prefix frontend run dev`. Vite proxies API requests to the local backend.

## Test the dashboard

`python run.py test` builds the native bridge and runs the C++ and Python suites. Playwright starts a separate local server on port 8173 for browser tests. Leave that port free.

```bash
npm --prefix frontend ci
npm --prefix frontend run build
python run.py test
python run.py demo
cd frontend
npx playwright install chromium
cd ..
npm --prefix frontend test
```
