[![CI](https://github.com/rhit-has/orderbook/actions/workflows/ci.yml/badge.svg)](https://github.com/rhit-has/orderbook/actions/workflows/ci.yml)

# Order Book — Month 1 Skeleton

A correctness-first limit order book and matching engine in modern C++17.
This is the Month 1 milestone: get the mechanics right with straightforward
STL containers before optimizing anything.

## What's here

- `Order` — a single order: id, side, price, quantity, insertion sequence
- `Trade` — a single execution (buy id, sell id, price, quantity)
- `PriceLevel` — FIFO queue of resting orders at one price (time priority)
- `OrderBook` — two `std::map`s (bids sorted high-to-low, asks low-to-high)
  plus an `unordered_map` from order id to location, for O(log n) cancel

## Behavior implemented

- `addLimitOrder` — matches against the opposite side as far as price
  allows, rests any unfilled remainder
- Price-time priority: better prices fill first; at the same price, earlier
  orders fill first
- Partial fills, multi-level fills, price improvement (a marketable order
  fills at the resting order's price, not its own limit)
- `cancelOrder` — O(log n) removal via the location map
- `modifyOrder` — v1 is cancel + re-submit (loses time priority); see below

## Build

With CMake:
```
mkdir build && cd build
cmake .. -DCMAKE_BUILD_TYPE=Release
make
./orderbook_demo
ctest        # or ./orderbook_tests directly
```

Or directly with g++ (no CMake required):
```
g++ -std=c++17 -O2 -Iinclude src/PriceLevel.cpp src/OrderBook.cpp src/main.cpp -o demo
./demo
```

## Known simplifications (intentional, for Month 1)

- `modifyOrder` always loses time priority, even on a pure quantity
  decrease. Real exchanges preserve priority in that case — worth fixing
  once the rest is solid.
- Matching is single-threaded, synchronous, no persistence.
- Price levels use `std::map<double, PriceLevel>`, which is a red-black
  tree — fine for correctness, but not cache-friendly. This is deliberate:
  Month 2 is "benchmark this, find out why it's slow, then fix it."

## Roadmap (from the 10-month plan)

1. **Month 1 (this)** — correctness: STL containers, basic tests
2. **Month 2** — benchmark with `perf`, replace `std::map` price levels with
   a flat/array-based structure, add a custom allocator to kill heap
   allocations in the hot path, publish before/after latency numbers
3. **Month 3** — lock-free SPSC ring buffer to decouple market data
   ingestion from matching; wire a simple strategy into Alpaca's paper
   trading API and go live

## Suggested first exercises before moving on

- Add a `modifyOrder` that preserves priority for quantity-only decreases
- Add market orders (no price limit, must fill immediately or be rejected)
- Add an order book snapshot/depth query (top N levels each side)
- Try `-O0` vs `-O2` on the test suite timing to get a feel for what the
  compiler is doing for you — useful intuition before Month 2's profiling
