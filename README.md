# Orderbook | Matching engine and trading simulator

[![Build and tests](https://github.com/rhit-has/orderbook/actions/workflows/ci.yml/badge.svg)](https://github.com/rhit-has/orderbook/actions/workflows/ci.yml)

Explore how a trade happens, then test a trading strategy on historical prices. The **v1.1 dashboard** puts both parts of the project in your browser.

- The **matching engine** accepts individual buy and sell orders. It decides who trades, at what price and how many shares change hands.
- The **trading simulator** uses daily fund prices to decide what to hold. It can compare simple rules with three machine learning models on historical data.
- The **dashboard and REST API** let you enter simulated orders, watch the book change and inspect decisions from saved backtests.

The daily backtest uses opening prices and runs independently of the order book. You can run both demos offline after setup, without a brokerage account.

[Get started](#get-started) · [Launch the dashboard](#launch-the-dashboard) · [REST API guide](docs/dashboard.md#local-api) · [Explore the strategy](#how-the-strategy-works) · [Read the results](#historical-results) · [Find the code](#where-to-look-in-the-code)

![Orderbook terminal showing SIM0 candles, the bid and ask queues, a limit order ticket, trades and cumulative market depth](docs/images/terminal.png)

## How one order becomes two trades

An **order book** is a list of buyers and sellers waiting to trade. A **bid** is a price someone offers to pay. An **ask** is a seller’s requested price. A **limit** sets the highest price a buyer will pay or the lowest price a seller will accept.

In the [C++ demo](src/main.cpp), order #7 offers to buy 60 shares at up to $101 per share. Each completed part of that purchase is called a **fill**.

![Order 7 buys 30 shares from order 2 at $100.50 and 30 from order 1 at $101. Order 4 waits behind order 1.](docs/images/order-fill.svg)

**Best price first.** Order #2 sells all 30 shares at $100.50. The buyer pays the asking price, even though they were willing to pay more.

**First in line breaks a tie.** Two sellers ask the same price. Order #1 arrived before #4, so it sells the next 30 shares. Order #1 keeps its place with 20 shares left. The buyer paid an average of $100.75 per share.

## Get started

Use Python 3.12, CMake 3.20 or newer and a C++17 compiler. On Windows, install Visual Studio Build Tools with **Desktop development with C++** and CMake. On macOS or Linux, use Clang or GCC with CMake.

If you need a local copy, open a terminal and run these commands.

```bash
git clone https://github.com/rhit-has/orderbook.git
cd orderbook
```

From the repository root, set up Python once. The `test` command builds and verifies both programs. The `demo` command trains the models on simulated prices.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py test
.\.venv\Scripts\python.exe run.py demo
```

**macOS or Linux**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py test
python run.py demo
```

Open `out/demo/report.md` for the results and `out/demo/equity.png` for a chart. These prices have built-in trends so you can check whether the models detect them.

### Launch the dashboard

Install Node.js 22.12 or newer with npm for the web interface. From the repository root, run the command for your platform. It builds the C++ worker, installs frontend packages on first use, builds the interface and starts one local server.

| Platform | Command |
| --- | --- |
| Windows PowerShell | `.\.venv\Scripts\python.exe run.py dashboard` |
| macOS or Linux with the virtual environment active | `python run.py dashboard` |

Open [Terminal](http://127.0.0.1:8000/). Press **Pause**, choose **Buy**, click **Ask**, set the quantity to one share and submit. Check **Order history** to see the fill. The matching engine processes orders even while the simulated clock is paused.

Open [Research](http://127.0.0.1:8000/#research) to compare saved backtests. Click the equity curve or move the slider to read the strategy's decisions for a trading day. The demo command above generates the first report. You can use the terminal without running a backtest.

Open [API docs](http://127.0.0.1:8000/docs) for interactive requests, or run `python run.py api` to start the backend alone. The market API uses integer cents and whole shares. The terminal displays dollars.

**Local simulation only.** Tabs share one order book. Restarting clears simulated orders. The API has no authentication or brokerage connection. Keep it on localhost. See the [dashboard guide](docs/dashboard.md) for a worked order, request examples and browser tests.

### Replay the matching example

After the build, run `.\build\Release\orderbook_demo.exe` in PowerShell for a Visual Studio build or `./build/orderbook_demo` for a typical macOS or Linux build. Prices in the terminal are in cents. Look for these lines near the end.

```text
Order #7: Buy 60 @ 10100
  trade: buy#7 x sell#2 @ 10050 qty 30
  trade: buy#7 x sell#1 @ 10100 qty 30
Best bid: 9900 | Best ask: 10100
```

<details>
<summary>Build just the matching demo without Python</summary>

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release --target orderbook_demo
```

Then run the executable for your platform as shown above.

</details>

## How the strategy works

The strategy checks whether prices have risen or fallen over roughly three, six and twelve months. It compares each move with the fund’s usual fluctuations. A 5% rise means more for a stable fund than for one that swings 5% every week.

![Example of the daily backtest. At the close, the strategy measures a trend and targets 50 shares. It holds 40, so it simulates buying 10 at the next available open.](docs/images/daily-strategy.svg)

Python trains three models. C++ uses their estimates to adjust how many shares to hold.

| Model | Question it tries to answer | How it affects the strategy |
| --- | --- | --- |
| Regime | Is the next month likely to be unusually volatile? | Reduces exposure when volatility looks likely to rise. |
| Trend | How likely is the trend to continue over the next month? | Gives stronger forecasts more weight. |
| Return | How large might the next month's move be relative to usual fluctuations? | Raises or lowers the target size according to the expected payoff. |

The [default settings](config/default.cfg) cap each target position at 35% of portfolio value. Total exposure, counting both long and short positions, is capped at 150%. A **drawdown** is the loss from the portfolio's previous peak. The strategy starts reducing exposure at a 10% drawdown and targets zero positions at 20%. Prices can move between the decision and the fill.

## Historical results

We trained the models once on data through December 2022 and kept them fixed for the next three years. Both versions started in cash and used the same trading rules and cost assumptions. Only one used the models to adjust position sizes.

![From January 2023 through December 2025, a simulated $100 ended at $108.17 with models and $102.14 with rules alone. Both portfolios fell below $100 during the test.](docs/images/holdout.svg)

The test covered **752 trading days across 11 exchange-traded funds (ETFs)** from January 3, 2023 through December 31, 2025. It used adjusted Yahoo Finance prices and three FRED series covering [credit spreads](https://fred.stlouisfed.org/series/BAA10Y), the [yield curve](https://fred.stlouisfed.org/series/T10Y2Y) and [market volatility](https://fred.stlouisfed.org/series/VIXCLS).

| Measure | With models | Rules only | How to read it |
| --- | ---: | ---: | --- |
| Annualized return | 2.7% | 0.7% | Average compounded growth per year |
| Annualized volatility | 7.0% | 8.7% | How much returns varied, expressed on a yearly scale |
| Sharpe ratio | 0.41 | 0.13 | Average return relative to volatility, assuming cash earned zero |
| Maximum drawdown | 7.8% | 11.9% | Largest decline from a previous peak |

**These results describe one historical simulation.** The fund list favors survivors, and vendors can revise historical data. The simulation includes trading and financing costs but assumes complete fills at the next available open. It leaves out market impact and broker-specific restrictions.

### Run your own comparison

In the commands below, use `.\.venv\Scripts\python.exe` in place of `python` on Windows if you have not activated the environment.

A **holdout** reserves later dates for testing. Choose the cutoff before reviewing performance. The code excludes any training example whose outcome over the next 21 trading days reaches the cutoff. It saves the frozen models separately from the annual models used for paper trading.

```bash
# Offline practice after running demo
python run.py holdout --data-dir data/demo --start 2018-01-01

# Download historical prices and economic data, then test from 2023 onward
python run.py holdout --start 2023-01-01
```

Open `out/holdout/2023-01-01/` for the report, training dates and daily returns. Fresh downloads may include newer dates or revisions.

<details>
<summary>Repeat the chart with a saved dataset</summary>

The chart uses 2005–2025 data. The raw files stay local. With that snapshot in `data/history/`, run the following command.

```bash
python run.py holdout --data-dir data/history --start 2023-01-01
```

Use the same `bars.csv` and `macro.csv` formats as `data/demo/`. Without `macro.csv` the engine sets macro inputs to zero and the report identifies a price-only run. Compare the file fingerprints in `report.md` to check whether two runs used the same inputs.

</details>

## Testing and speed

Run `python run.py test` for the C++ and Python suites. Tests compare two matching engines on 250,000 randomized operations, verify that copied books stay independent and check that changing future prices cannot change the frozen models. Broker tests use a local fake account.

The [browser suite](docs/dashboard.md#test-the-dashboard) exercises order entry, chart controls, API recovery and saved research in a separate simulation. It checks desktop and phone layouts.

Run `python run.py bench` to replay two million synthetic orders and cancellations. Compare **throughput** (messages per second) and **p99 latency** (the time within which 99% of measured operations finished).

| Implementation | How it works | Trade-off |
| --- | --- | --- |
| [OrderBook](src/OrderBook.cpp) | Sorts prices and keeps a first-in, first-out queue at each price. | Easy to inspect. Canceling searches the queue at that price. |
| [FlatOrderBook](include/FlatOrderBook.h) | Reserves space for orders and tracks active prices with a bitmap. | Faster lookup within a fixed price range and order capacity. |
| [FlatOrderBook with SpscRing](include/SpscRing.h) | One thread feeds messages to a second thread that matches orders. | Separates input from matching and adds a handoff between threads. |

In both books, reducing quantity at the same price keeps the order's place. Increasing quantity or changing price sends it to the back of its new queue. A flat-book fill callback must never throw or call back into the book.

## Optional paper trading

The [Alpaca paper account](https://docs.alpaca.markets/us/docs/paper-trading) integration uses simulated money. The client connects only to the paper endpoint. **The demos and tests require no API keys.**

<details>
<summary>Set up paper trading, preview orders and handle a stop</summary>

1. Run `python run.py real` to download data, train the annual models and backtest. This command sends no orders. Retrain each January.
2. Set `ALPACA_KEY_ID` and `ALPACA_SECRET_KEY` in your environment for a dedicated paper account. Keep credentials out of Git.
3. At least 15 minutes after the trading session closes, run `python run.py paper` to preview the next orders. It reads the paper account without sending orders or updating its saved state.
4. Only `python run.py paper --submit` sends paper orders. Review the plan first. The runner checks the session, current prices, models and account before submission.

**If a run stops**, inspect `state/submission.json` and the broker's orders and positions. The next run checks the previous orders by client ID, verifies full fills and compares the resulting holdings with the account. Missing or inconsistent fills block the next plan. Never clear a lock or journal just to force a retry.

**After a hard drawdown stop**, only closing orders are allowed. A rebound or restart keeps the stop active. Once the account has no positions or open orders and fills have been reconciled, `python run.py reset-stop` resets the saved peak to current equity without sending orders. The backtest uses a timed cooldown instead.

</details>

## Where to look in the code

| Goal | Start here |
| --- | --- |
| Follow a single order from entry to fill | [Demo](src/main.cpp) · [Matching logic](src/OrderBook.cpp) · [Tests](tests/test_orderbook.cpp) |
| Change the browser interface | [React entry point](frontend/src/main.tsx) · [Terminal](frontend/src/Terminal.tsx) · [Research](frontend/src/Research.tsx) |
| Trace a REST request into C++ | [FastAPI](api/main.py) · [Simulator](api/market.py) · [Native bridge](src/book_bridge.cpp) |
| Change the trading rules or risk limits | [Settings](config/default.cfg) · [Decision logic](src/quant/strategy.cpp) |
| Understand training and historical evaluation | [Training](research/train.py) · [Holdout](research/holdout.py) · [Backtest](src/quant/backtest.cpp) |
| Inspect broker checks and recovery | [Paper orders](research/paper_trade.py) · [Fill checks](research/reconciliation.py) |
| Go deeper into the math and design | [Project guide](GUIDE.md) · [Original system audit](AUDIT_REPORT.md) · [Continuous integration](.github/workflows/ci.yml) |
