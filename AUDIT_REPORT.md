# Order book and systematic trading system — verification and improvement audit

**Audit date:** 2026-12-21 (New York) / 2026-12-22 (UTC). Source: supplied `orderbook_trading_system.zip`.

## Executive result

The original passed 3 CTest suites and 15 pytest tests. The revised source passed all 3 expanded CTest suites and 25 pytest tests, plus GCC AddressSanitizer/UndefinedBehaviorSanitizer, Clang Debug with warnings as errors, and ThreadSanitizer for the flat book and SPSC tests. The full synthetic training/evaluation pipeline and both demonstration programs completed. No real-market performance or broker execution is certified.

## Changes and rationale

| Area | Problem and fix |
|---|---|
| Matching | Full flat pool rejected even crossing orders. Now a crossing order may match without needing a new slot, or free a slot before resting. Both engines preserve time priority on same-price size reductions, validate sides, and reject aggregate level quantity overflow before invalid changes. Flat pool/price-band index limits are validated. |
| Risk | Existing overweight and over-gross positions are corrected even inside the trading band. Closing and sign-flipping orders bypass the band. Invalid/non-finite settings and unsafe integer conversions are rejected. Backtest stops before calculating exposure ratios on insolvent equity. |
| Data | Date parsing and finite-number parsing reject malformed inputs. Macro date duplicates are rejected. A stale current close is for valuation only, not a fresh entry signal; labels with missing future bars are excluded. |
| Model | Strict file validation, duplicate feature rejection, checked prediction length, finite inputs and outputs, and explicit model schedule dates. Single-class classifications export smoothed constants; undefined fold metrics are marked NaN and valid folds counted. Retraining stages the new schedule and restores the old schedule on rename failure. |
| CLI | Unknown/duplicate options, malformed positions, unsupported symbols, missing prediction files, invalid dates and non-finite inputs are rejected. Output precision increased to 17 digits. |
| Evaluation | Equal-weight benchmark now holds fixed initial holdings rather than daily rebalancing; benchmarks start at the first close. Invalid/insolvent variant comparisons fail explicitly. DSR and PBO caveats are stated; cost sensitivity is separate from the 11 strategy variants. |
| Paper | Every symbol must have a current session bar. Dedicated account required; fractional and unmanaged holdings rejected. Submissions require a current-year model and session close plus 15 minutes. Dry-run is read-only. Atomic peak/journal writes, exclusive local lock, deterministic order IDs, and fail-stop after uncertain responses reduce duplicate/partial-submission risk. Journal must be reconciled manually after failure. |

Regression coverage added for full capacity crossing, FIFO reduction and increase, invalid sides, overflow, ring capacity/wrap-around, stale signals, gross and position caps, invalid settings, malformed CLI/model inputs, incomplete labels, single-class exports, undefined statistics, stale symbols, unsupported holdings, current-year models, and failed/duplicate submissions. Tests remain active in Release.

## Test evidence

| Check | Result |
|---|---|
| Original test suite | 3/3 CTest, 15/15 pytest |
| Revised test suite | 3/3 CTest, 25/25 pytest |
| GCC 14.2 Release | Pass |
| Clang Debug (`-Wall -Wextra -Wpedantic -Werror`) | Pass |
| GCC Debug ASan + UBSan, warnings as errors | Pass |
| GCC ThreadSanitizer (flat book and queue) | Pass |
| Differential matching | 250,000 random operations across five seeds; matching trades and sampled depth/best prices |
| SPSC | 300,000 ordered transfers across two threads plus 10,000 single-slot cycles |
| Random-walk sanity | Mean annualized Sharpe approximately -0.031 across 30 runs |
| Python/C++ model parity | Pass (three learned model types and two constant classifiers) |
| Synthetic full pipeline | Pass (10 yearly schedules, 5,208 labeled rows, 11 model/rule variants and four cost scenarios) |
| Simulated execution | Pass (2,000 trials per method) |
| Alpaca | Local HTTP mock only; no external order submitted |

See the raw logs in `verification/`. The test runtime and benchmark are machine-specific; parallel builds affected some test timings.

## Benchmark and synthetic performance

One local revised benchmark (2 million operations; checksum 154427778): reference 316.3 ns/op (3.16M ops/s); flat 58.2 ns/op (17.19M ops/s); flat + ring 118.0 ns/op (8.47M ops/s). The flat engine was about 5.4x faster than the reference in this run. These are not production throughput guarantees or a controlled before/after performance study.

Synthetic data (2012-01-02 to 2021-07-08, deliberately trend-bearing): full strategy CAGR 8.9%, volatility 6.3%, Sharpe 1.37, max drawdown 10.2%; rules only 9.4%, 7.6%, 1.22, 14.7%. Equal-weight buy-and-hold 2.6%, 7.7%, 0.38, 31.3%. Regime model walk-forward AUC 0.805, trend AUC 0.489, return rank correlation 0.056. These are implementation checks, not evidence of a profitable strategy. Regime+trend had a higher synthetic Sharpe (1.44); no model is selected or optimized on this result. At 20 bps slippage, full-system synthetic Sharpe fell to 0.78. See the complete generated report and chart in `verification/`.

## Remaining limitations and decisions

- **Real data / broker not verified.** The environment has no yfinance installed and no supplied historical market data or paper credentials. No real market downloads, broker connections, or order submissions were attempted. Yahoo/FRED formats were tested with fixtures. Actual Alpaca acceptance, execution timing, rate limits, buying power, shortability, and reconciliation need a dedicated paper-account integration run.
- The strategy and model hyperparameters remain unchanged, rather than optimizing to synthetic returns. The dataset has designed trends. FRED's current values may be revised and release delays vary; present-day ETF selection may cause survivorship bias. A truly point-in-time research dataset and untouched holdout are still needed.
- The backtest assumes adjusted prices, full next-open fills, constant slippage and simplified financing. Actual gaps may violate close-based caps; no broker margin/liquidity simulation, separate corporate-action cash accounting, fill reconciliation, or intraday stop is present. Paper flips occur across runs; paper hard stops require manual reset, unlike the timed backtest cooldown.
- A missing bar prevents a new signal but a carried close still marks existing positions; a liquidation may only fill when trading resumes. Historical data gaps can affect rolling estimates. DSR assumes independent returns and PBO is diagnostic, not a probability of future profitability. Cross-validation can train on data after test folds; walk-forward is the chronological estimate.
- Paper safety is intentionally conservative: dedicated whole-share account, same-session-date submission after close plus 15 minutes, current-year model, no automatic retry, and read-only dry runs. Local locks/journals protect one state directory, not multiple machines. Broker acceptance is not fill confirmation. Use manual reconciliation on failures. Peak history can be distorted by deposits/withdrawals and must be reviewed.
- Order book callback must not throw/reenter; matching is single-threaded. Fixed-size flat book has bounded price range/pool and expected rather than strict worst-case O(1) hash operations. No exchange connectivity, persistence/replay, or latency guarantee.
- Tested Linux GCC and Clang only; Windows/macOS builds and live network behavior remain unverified. No claim of exhaustive correctness; CI should rerun all tests on deployment hardware.

## Reproduce

```bash
python -m venv .venv
# activate the environment for your platform
pip install -r requirements.txt
python run.py test
python run.py demo
python run.py bench
# After building:
./build/qt execution --shares 20000 --trials 2000
```

Only after reviewing real-data quality and risk assumptions, use `python run.py real` to train on actual data and `python run.py paper` for dry runs. Do not enable submission until you have reconciled the plan and confirmed a dedicated PAPER account. The archive contains no credentials, compiled binaries, downloaded prices, or actual account state.
