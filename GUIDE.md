# Guide: how this project works and why

The README tells you how to run things. This guide explains the ideas, the math and the code, assuming you know C, Java and basic machine learning but not trading.

1. [The big picture](#1-the-big-picture)
2. [What to read, in order](#2-what-to-read-in-order)
3. [One trading decision, start to finish](#3-one-trading-decision-start-to-finish)
4. [The three models](#4-the-three-models)
5. [The backtester](#5-the-backtester)
6. [How to read report.md](#6-how-to-read-reportmd)
7. [Paper trading](#7-paper-trading)
8. [The order book](#8-the-order-book)
9. [What the results say so far](#9-what-the-results-say-so-far)
10. [Interview questions](#10-interview-questions)
11. [Exercises](#11-exercises)
12. [Glossary](#12-glossary)

## 1. The big picture

The project has two parts that solve different problems.

**The trading system decides what to own.** Once a day it looks at prices, works out which funds are trending, decides how much of each to hold, and produces orders. Speed doesn't matter here. Correctness and honest testing do.

**The order book is what an exchange runs.** It takes in buy and sell orders and matches them. Here speed is the whole point.

They meet in one place: `qt execution` uses the fast order book to compare buying everything at once with buying in slices. The daily strategy itself doesn't need a fast order book, and it's better to say so than to imply that it does.

**The bet.** Assets that have gone up over the past 3 to 12 months have tended to keep going up for a while, and the same for falls. This is called time-series momentum. The usual explanations are that people react slowly to news, then pile in late, and that some investors, such as companies hedging, trade for reasons other than profit. The standard reference is Moskowitz, Ooi and Pedersen, "Time Series Momentum" (2012). The idea is well known, so the interesting part of this project is how carefully it's built and tested.

```
bars.csv, macro.csv
      |
      v
features --> trend signal --> 3 models --> sizing --> risk cuts --> orders     (C++, daily)
      |                          ^
      v                          |
labels --> training --> model files                                            (Python, yearly)
```

## 2. What to read, in order

| Order | File | What to look for |
|---|---|---|
| 1 | `include/quant/strategy.h` | The settings, and what a decision contains |
| 2 | `src/quant/strategy.cpp` | `view()` builds features, `decide()` sizes positions. **The heart of the system.** |
| 3 | `src/quant/backtest.cpp` | The four numbered steps in the daily loop |
| 4 | `research/train.py` | `add_labels()` defines what the models learn. `train()` retrains each year. |
| 5 | `research/validation.py` | Four short functions, one per statistical check |
| 6 | `research/evaluate.py` | Which variants are run, and how the report is made |
| 7 | `research/paper_trade.py` | Every reason `run()` refuses to trade |
| 8 | `tests/test_quant.cpp` | Each test names a promise the system makes |
| 9 | `src/OrderBook.cpp`, then `include/FlatOrderBook.h` | The same rules, simple and then fast |
| 10 | `include/SpscRing.h` | The memory ordering comment at the top |

Supporting files: `market_data.cpp` loads CSVs, `model.cpp` runs trained models, `main.cpp` is the command line, `fetch_data.py` downloads data, `make_synthetic.py` makes fake data, and `run.py` ties it together.

## 3. One trading decision, start to finish

This is a real decision from the demo: asset SIM4 at the close of 2018-06-15, with an account worth $164,940. After running the demo you can find it in `out/demo/decisions.csv`.

### Step 1: volatility

Volatility is how much the price typically moves in a day. SIM4's daily log returns over the last 63 trading days have a standard deviation of 0.397%. To express it per year, multiply by the square root of 252, the number of trading days in a year:

`0.00397 x sqrt(252) = 0.063`, or 6.3% a year. This is a quiet asset.

### Step 2: the trend signal

A 5% rise means a lot for a quiet asset and little for a wild one, so momentum is measured in standard deviations:

`z = ln(P_now / P_past) / (d x sqrt(n))`

- `z`: momentum, in standard deviations
- `P_now`, `P_past`: price now, and `n` trading days ago
- `d`: daily volatility
- `n`: lookback in trading days (63, 126 or 252, about 3, 6 and 12 months)

For SIM4 the three values are 2.46, 3.87 and 4.83. Each is limited to the range -1 to 1, then averaged. The signal is **1.0**, the strongest possible uptrend. Limiting stops one extreme lookback from dominating.

### Step 3: ask the models

| Model | Output | Effect |
|---|---|---|
| Trend | 57.3% chance the trend pays off | multiplier `1 + 4 x (0.573 - 0.5) = 1.29` |
| Return | expects +0.23 standard deviations | multiplier `1 + 2 x 0.23 = 1.46` |
| Regime | 10.8% chance of high volatility | used in step 6 |

Both multipliers are limited to the range 0 to 2, so a model can shrink or double a position but never flip its direction.

### Step 4: equal risk

`raw weight = signal x trend multiplier x return multiplier / volatility`

`1.0 x 1.29 x 1.46 / 0.063 = 30.0`

Dividing by volatility is the key step. It gives calm assets bigger positions, so each one contributes similar risk rather than similar dollars.

### Step 5: scale the whole portfolio to 10% volatility

Positions partly cancel or reinforce each other, so portfolio risk depends on correlations:

`portfolio volatility = sqrt( sum over all pairs i, j of  w_i x w_j x v_i x v_j x c_ij )`

- `w_i`: raw weight of asset i
- `v_i`: its yearly volatility
- `c_ij`: correlation between assets i and j over 126 days, pulled 20% toward zero because measured correlations are noisy

That comes to 4.746 that day. The target is 0.10, so every weight is multiplied by `0.10 / 4.746 = 0.0211`. SIM4 becomes `30.0 x 0.0211 = 0.63`, or 63% of the account.

If the average signal across all assets is weak (below about 0.67), the target shrinks too. Otherwise the system would magnify feeble signals up to full risk.

### Step 6: limits, then risk cuts

1. **Position cap:** no position above 35%, so 63% becomes 35%.
2. **Total cap:** all positions together may be at most 1.5 times the account. They add up to 1.846, so everything is multiplied by `1.5 / 1.846`. SIM4 is now 28.4%.
3. **Regime cut:** `1 - 0.5 x 0.108 = 0.946`, giving **26.9%**.
4. **Drawdown brake:** no cut until the account is 10% below its peak, then a straight line down to zero at 20% below.

The order matters. The first version applied the cuts *before* the total cap, so the cap could cancel them: halving positions that were at 3 times the account still left 1.5 times. Checking a day by hand, exactly as above, is what exposed it. `testRiskLimits` now guards against it.

### Step 7: shares and orders

26.9% of $164,940 at $209.90 a share is 211 shares. The account already holds 216. That difference is worth about $1,050, below the trade band of 1.5% of the account ($2,474), so **no order is placed**. Small adjustments cost more than they're worth.

SIM7 did trade that day: target 351, held 312, so it bought 39 shares worth $2,944.

## 4. The three models

All three learn from the same weekly rows, and each answers a different question.

| | Regime | Trend | Return |
|---|---|---|---|
| Question | Will next month be more volatile than the past year? | Will following the trend work this month? | How much will it make, in standard deviations? |
| Type | Logistic regression | 60 small gradient-boosted trees | Ridge regression |
| Main inputs | Volatility, correlation, credit spread, VIX | Momentum, trend strength, plus the market state | Same as trend |

**Why simple models?** Monthly returns are almost entirely noise. A flexible model will memorize the noise. The trees are only two levels deep, and the ridge penalty is deliberately heavy.

**The trend label (triple barrier).** Fixed-horizon labels ignore the path a trade takes. Instead, imagine entering at the next open with three exits: a gain of one standard deviation, a loss of one standard deviation, or 21 days passing. The label is "win" if the gain comes first, or if time runs out with a profit.

**Meta-labeling.** The rule in step 2 picks the direction. The trend model only judges whether to trust it. This split keeps the model's job small and means it can't invent trades of its own. Both ideas come from Marcos Lopez de Prado's *Advances in Financial Machine Learning* (2018).

**"side_" features.** For a falling asset we'd be short, so its momentum features are flipped. A positive value always means "agrees with our position", which lets one model learn from rises and falls together.

**Walk-forward training.** The 2018 model learns only from rows whose outcomes were fully known before 2018-01-01. A new set is trained each year and saved in a dated folder, and the C++ engine picks the newest folder dated on or before each day.

**From Python to C++.** `Fitted.save()` writes the model as plain text and `model.cpp` reads it. One subtle detail: scikit-learn's trees store features as 32-bit floats but thresholds as 64-bit. C++ must do the same, or values near a threshold can take a different branch. A test requires the two to agree to 1e-9.

## 5. The backtester

Each simulated day runs in this order:

1. Yesterday's orders fill at today's **open**, plus 3 basis points of slippage.
2. Interest and short-selling fees are charged, then the account is valued at the close.
3. The drawdown brake is updated. After a hard stop, the system sits out for 21 days.
4. Tomorrow's orders are decided from today's **close**.

**Look-ahead bias** means accidentally using information from the future. It's the most common reason backtests look great and then fail. The defenses here:

| Risk | Defense |
|---|---|
| Trading at a price you used to decide | Decide at the close, fill at the next open |
| Training on the future | Yearly models, using only finished labels |
| Using economic data before it was published | FRED values are delayed 4 trading days |
| A bug nobody noticed | A test deletes the future and checks that past decisions don't change |
| Any other leak | On random prices, average Sharpe must be close to zero |

The random-walk test is a useful sanity check, but it cannot prove absence of leakage. FRED revisions and present-day universe selection remain limitations.

**Why the features live in C++ only.** Many teams compute features once in Python for research and again in C++ for trading, and the two slowly drift apart. Here Python asks the C++ program for its training features, so there's only one version.

## 6. How to read report.md

**Sharpe ratio:** average return divided by volatility, per year. As a rough feel, 0.4 to 0.5 is typical of the stock market over long periods, and a real, after-cost 1.0 is very good. If you see 3, look for a bug.

**Max drawdown:** the worst fall from a peak. It's often what makes people abandon a strategy.

**Deflated Sharpe.** Try 100 worthless strategies and the best will look good by luck. This adjusts for that:

`DSR = Phi( (S - S0) x sqrt(T - 1) / sqrt(1 - g x S + (k - 1) / 4 x S^2) )`

- `DSR`: the deflated Sharpe, a probability from 0 to 1
- `Phi`: the normal distribution's cumulative probability
- `S`: the strategy's daily Sharpe ratio
- `S0`: the best daily Sharpe you'd expect from luck, given how many variants were tried and how much their results varied
- `T`: number of days
- `g`, `k`: skewness and kurtosis of the daily returns (lopsidedness and fat tails)

It only works if every variant you tried is counted. If you test 40 more settings by hand and report the best, the number is wrong. Add them to `evaluate.py`.

**Overfitting probability.** Split history into 10 blocks. Use every combination of 5 to pick the best variant, then see how it ranks on the other 5. If the winner usually lands in the bottom half, choosing by backtest is no better than guessing. Many variants here are close cousins, so treat this as a rough signal.

**Sharpe gain from the models.** The most important line. It compares the full system with the plain rules, and gives a range by resampling the history in one-month blocks. If the range includes zero, you can't claim that the models help.

**Purged cross-validation.** Ordinary cross-validation leaks here, because a label covers the next 21 days, so a training row can share days with a test row. Purging drops those rows, and an embargo drops another 21 days after each test period.

**Model quality.** AUC is the chance that the model ranks a random "yes" above a random "no". 0.5 is a coin flip.

## 7. Paper trading

After the close, `python run.py paper` downloads prices, reads your paper account, calls the same C++ decision code, and prints orders. With `--submit` it sends day market orders to the paper broker. Next-open full fills are a backtest assumption, not a guarantee of actual broker execution.

It stops if prices for any symbol are stale, the account is blocked, positions are unsupported, current-year models are missing, or the session is not safely closed. It also uses deterministic client order IDs, a local submission lock and a persistent journal. After an uncertain response, reconcile the broker and journal before submitting again. Dry runs never write state.

Two behaviors to know:

- **Long to short takes two days.** It closes the position first and opens the opposite one on the next run.
- **The drawdown stop needs you.** The backtest uses a timed cooldown. In paper trading, a hard stop persists across restarts and rebounds. Review the account and confirmed fills, then use `python run.py reset-stop` only when flat. It checks the journal and open orders and resets the peak without placing an order.
- **Verify fills before planning again.** The journal records the position before each batch. The next run looks up the client order IDs and checks filled quantities, average prices and resulting positions. Any discrepancy blocks the next plan. Inspect the broker and the journal before retrying.

## 8. The order book

**The rules.** Better prices trade first, and at equal prices the earliest order goes first. Prices are whole numbers of cents, because floating-point rounding could split one price into two levels.

**Why the first version is slower.** `std::map` is a tree whose nodes are scattered in memory, and each order is a separate heap allocation. Following those pointers causes cache misses, and a trip to main memory costs roughly 100 ns. That's the real cost, more than the O(log n).

**What the fast version changes:**

| Problem | Solution |
|---|---|
| Finding a price level | A flat array indexed by `price - minPrice` |
| Allocating memory per order | A pool created at startup, with a free list |
| Cancel scans the whole level | Orders form a doubly linked list, so removal is O(1) |
| Finding the best price | A two-level bitmap: one instruction finds the first set bit among 64 levels |
| Looking up an order by ID | A flat hash table that shifts entries back on delete, so lookups stay short |

The price is flexibility: the price range and maximum order count are fixed at startup.

**How we know it's right.** Both books get the same 250,000 random operations and must produce identical trades and depth. This is differential testing: the simple version is the answer key for the fast one.

**The ring buffer** passes messages from one thread to another without locks. The producer writes the data, then does a *release* store on the tail index. The consumer does an *acquire* load of that index before reading. This guarantees that if the consumer sees the new index, it also sees the data. The two indexes sit on separate cache lines so the threads don't slow each other down (false sharing).

**Reading the benchmark.** The per-operation average is lower than the median latency, which looks impossible. Timing each operation alone adds clock overhead and stops the CPU from overlapping work. Use the average for throughput, and compare the percentiles only with each other.

## 9. What the results say so far

| Data | Full system | Rules only | Buy and hold | Meaning |
|---|---|---|---|---|
| Simulated, trends built in | 1.37 | 1.22 | 0.27 | The code can find a trend that exists |
| Simulated, no trends (5 runs) | -0.24 | -0.17 | | It doesn't invent profit from noise |
| Real S&P 500 and NASDAQ, 2004-2018 | 0.24 | 0.20 | 0.45 | Weak, with a 12% worst fall versus 56% |

All values are Sharpe ratios after costs. Only the first row can be reproduced with `run.py`; the other two were one-off checks.

- **Only the regime model has shown skill:** AUC 0.81 on simulated data and 0.73 on real. Volatility comes in clusters, so it's much easier to predict than returns.
- **The trend and return models haven't.** On real data they scored 0.47 (a coin flip is 0.5) and -0.16 (no skill is 0).
- **Two similar stock indexes are a poor test.** Trend following depends on many different markets, so the 11-ETF run is the one that counts. It hasn't been run yet.

**Weak spots to raise before someone else does:**

- The ETFs were picked today, so failed funds are missing (survivorship bias).
- Some FRED values may have been revised since they were first published.
- Slippage is a flat assumption, not measured from fills.
- The multiplier strengths (4, 2 and 0.5) were chosen by judgment. If you tune them, count every try.

## 10. Interview questions

**Why should this make money?** Slow reaction to news and later herding, plus hedgers who accept a cost to shed risk. It's a known effect that has weakened as more people trade it.

**How do you know you didn't overfit?** I can't be certain. I limited it with simple models, yearly walk-forward training, a deflated Sharpe that counts every variant, and a no-trend control.

**Your models barely help. Why keep them?** The report tests that directly. The regime model earns its place by reducing risk. The other two are candidates for removal, depending on the ETF results.

**What was your worst bug?** The exposure cap was cancelling the drawdown brake. Every test passed. I found it by recomputing one day by hand, then added a test that halving the risk scale must halve every position.

**Why target volatility?** Volatility is predictable and returns mostly aren't. Holding risk steady stops wild periods from dominating the results.

**When does this strategy lose?** In choppy markets with no direction, and in sudden reversals such as a sharp rebound after a crash, because the signal needs weeks to turn.

**How much money could it manage?** At this size its trades are tiny next to daily volume in the large ETFs. Estimate it by capping each trade at about 1% of average daily volume. The least-traded fund sets the limit.

**Why is your fast order book fast?** Fewer cache misses and no allocation. The big-O improvement matters less.

**Why not Kafka or a mutex between the threads?** There's exactly one producer and one consumer in the same process, so neither locks nor a network hop are needed.

**Did you write all of this yourself?** Answer truthfully, including the use of AI tools. Then show that you understand it: change something live, or walk through section 3 from memory.

## 11. Exercises

Doing these is the fastest way to make the project yours.

1. **Recompute a decision.** Pick a day and asset in `decisions.csv` and reproduce its weight in a spreadsheet.
2. **Break it on purpose.** In `backtest.cpp`, fill orders at the same day's open instead of the next one. Watch the random-walk test fail, then undo it.
3. **Extend order book functionality.** Same-price reductions now preserve time priority in both books; next add depth snapshots and explicit market orders.
4. **Challenge the regime model.** Does it beat the simple rule "recent volatility is above its yearly average"? Use the `vol_ratio` feature alone and compare AUC.
5. **Remove a model.** If the ETF run shows that the trend or return model doesn't help, drop it and write down why. A documented rejection is worth more than a third model.
6. **Measure real slippage.** After a month of paper trading, compare fills with the opening price and replace the 3 bps guess.

## 12. Glossary

| Term | Meaning |
|---|---|
| Ablation | Switching parts off one at a time to see what each contributes |
| Basis point (bp) | 0.01% |
| Credit spread | Extra yield on risky company bonds over Treasuries. Rises when investors are nervous. |
| Drawdown | How far the account is below its highest point |
| ETF | A fund that trades like a stock, such as SPY for the S&P 500 |
| Gross exposure | The size of all positions added up, ignoring direction |
| Long / short | Profiting from a rise / from a fall |
| Regime | The market's current mood, here calm or volatile |
| Slippage | The gap between the price you expected and the price you got |
| TWAP | Splitting a large order into equal slices over time |
| Turnover | How much is traded per year relative to the account's size |
| VIX | The market's expected volatility for the S&P 500 |
| Yield curve | Long-term minus short-term Treasury yields |
