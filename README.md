[![CI](https://github.com/rhit-has/orderbook/actions/workflows/ci.yml/badge.svg)](https://github.com/rhit-has/orderbook/actions/workflows/ci.yml)

# Limit Order Book & Matching Engine (C++17)

A limit order book and matching engine built correctness-first: get the matching rules right with standard containers, prove them with tests, then benchmark and optimize.

**Status:** v1 matching core is complete and tested. Next: market orders and benchmarks.

## Features

- **Price-time priority:** better prices fill first; at the same price, earlier orders fill first
- **Partial fills and multi-level sweeps:** one order can fill against many resting orders across price levels
- **Price improvement:** a marketable order fills at the resting order's price, not its own limit
- **Cancel and modify:** modify returns any trades a new price creates
- **Input validation:** rejects duplicate IDs, zero quantity, and non-positive prices. A rejected modify leaves the original order untouched.

## Design

| Component | Structure | Why |
|---|---|---|
| Prices | `int64_t` ticks (cents) | Floating-point prices can split one price into two levels; integer ticks can't |
| Bids / asks | `std::map` (bids high→low, asks low→high) | Best price is always at `begin()` |
| Price level | FIFO `std::deque` of orders | Preserves time priority |
| Order lookup | `unordered_map` from order ID to (side, price) | Cancel jumps straight to the level |

**Complexity:** add is O(log n) to find the level, where n is the number of price levels. Cancel is O(log n + k), where k is the number of orders resting at that price, because removal scans the level's queue.

## Testing

- 10 unit tests covering matching, time priority, partial fills, price improvement, cancel, modify, and invalid input
- Uses a `CHECK` macro rather than `assert`, so the tests still run in Release builds
- CI runs every push on GCC and Clang (Debug and Release, warnings treated as errors), plus a run under AddressSanitizer and UBSan

## Build and run

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build
./build/orderbook_demo
ctest --test-dir build --output-on-failure
```

## Known limitations

- Modify is cancel + re-submit, so the order always loses time priority, even on a quantity-only decrease (real exchanges keep it)
- Single-threaded and in-memory, with no persistence
- `std::map` and `std::deque` are simple but not cache-friendly, which the benchmarks will measure

## Roadmap

1. **Market orders** and a depth snapshot (top N levels per side)
2. **Benchmarks:** throughput and median/p99 latency on a replay of millions of orders
3. **Optimization:** flat array-based price levels and fewer heap allocations in the hot path, with before/after numbers
4. **Concurrency:** a lock-free single-producer/single-consumer ring buffer between market-data input and matching
