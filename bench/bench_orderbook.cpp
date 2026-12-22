// Replays one identical, pre-generated order stream through both books.
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <random>
#include <thread>
#include <vector>

#include "FlatOrderBook.h"
#include "OrderBook.h"
#include "SpscRing.h"

using namespace orderbook;
using Clock = std::chrono::steady_clock;

struct Op {
    uint64_t id;
    Price price;  // 0 means cancel
    uint32_t quantity;
    Side side;
};

static std::vector<Op> makeStream(std::size_t n) {
    std::mt19937_64 rng(7);
    std::vector<Op> ops;
    std::vector<uint64_t> live;
    ops.reserve(n);
    uint64_t id = 1;
    double mid = 50000;
    std::normal_distribution<double> step(0, 0.3);
    std::exponential_distribution<double> depth(0.05);
    for (std::size_t i = 0; i < n; ++i) {
        mid += step(rng);
        const auto r = rng() % 100;
        // Cancels are ~45% of messages; real feeds are higher still.
        if (r < 45 && !live.empty()) {
            const std::size_t k = rng() % live.size();
            ops.push_back({live[k], 0, 0, Side::Buy});
            live[k] = live.back();
            live.pop_back();
            continue;
        }
        const Side side = rng() % 2 ? Side::Buy : Side::Sell;
        const bool crosses = r >= 92;
        double off = 1 + depth(rng);
        if (crosses) off = -3;
        const double px = side == Side::Buy ? mid - off : mid + off;
        ops.push_back({id, static_cast<Price>(px), static_cast<uint32_t>(1 + rng() % 100), side});
        live.push_back(id++);
    }
    return ops;
}

template <class Apply>
static void run(const char* name, const std::vector<Op>& ops, Apply makeApply) {
    double best = 1e18;
    for (int rep = 0; rep < 3; ++rep) {
        auto apply = makeApply();
        const auto t0 = Clock::now();
        for (const Op& op : ops) apply(op);
        best = std::min(best, std::chrono::duration<double, std::nano>(Clock::now() - t0).count());
    }
    std::vector<uint32_t> ns;
    ns.reserve(ops.size());
    auto apply = makeApply();
    for (const Op& op : ops) {
        const auto t0 = Clock::now();
        apply(op);
        ns.push_back(static_cast<uint32_t>(
            std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - t0).count()));
    }
    std::sort(ns.begin(), ns.end());
    auto pct = [&](double p) { return ns[static_cast<std::size_t>(p * static_cast<double>(ns.size() - 1))]; };
    std::printf("%-22s %7.1f ns/op  %6.2f M ops/s   p50 %4u  p99 %5u  p99.9 %6u ns\n", name,
                best / static_cast<double>(ops.size()), 1e3 * static_cast<double>(ops.size()) / best,
                pct(.5), pct(.99), pct(.999));
}

int main() {
#ifndef NDEBUG
    std::puts("WARNING: not a Release build, these numbers are meaningless");
#endif
    const auto ops = makeStream(2000000);
    std::vector<uint32_t> clock;
    for (int i = 0; i < 100000; ++i) {
        const auto t0 = Clock::now();
        clock.push_back(static_cast<uint32_t>(
            std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - t0).count()));
    }
    std::nth_element(clock.begin(), clock.begin() + 50000, clock.end());
    std::printf("%zu operations. Percentiles include ~%u ns of clock overhead.\n", ops.size(), clock[50000]);

    uint64_t traded = 0;
    run("OrderBook (std::map)", ops, [&] {
        return [&traded, book = OrderBook()](const Op& op) mutable {
            if (op.price == 0) book.cancelOrder(op.id);
            else for (const Trade& t : book.addLimitOrder(op.id, op.side, op.price, op.quantity)) traded += t.quantity;
        };
    });
    auto flat = [&] {
        return [&traded, book = FlatOrderBook(40000, 60000, 1 << 20)](const Op& op) mutable {
            if (op.price == 0) book.cancelOrder(op.id);
            else book.addLimitOrder(op.id, op.side, op.price, op.quantity, [&](const Trade& t) { traded += t.quantity; });
        };
    };
    run("FlatOrderBook", ops, flat);

    SpscRing<Op> ring(1 << 14);
    auto apply = flat();
    const auto t0 = Clock::now();
    std::thread feed([&] {
        for (const Op& op : ops)
            while (!ring.tryPush(op)) std::this_thread::yield();
    });
    Op op{};
    for (std::size_t i = 0; i < ops.size(); ++i) {
        while (!ring.tryPop(op)) std::this_thread::yield();
        apply(op);
    }
    feed.join();
    const double ns = std::chrono::duration<double, std::nano>(Clock::now() - t0).count();
    std::printf("%-22s %7.1f ns/op  %6.2f M ops/s   (feed thread -> ring -> matching thread)\n",
                "Flat + SPSC ring", ns / static_cast<double>(ops.size()), 1e3 * static_cast<double>(ops.size()) / ns);
    std::printf("checksum %llu\n", static_cast<unsigned long long>(traded));
}
