#include <random>
#include <thread>
#include <vector>

#include "FlatOrderBook.h"
#include "OrderBook.h"
#include "SpscRing.h"
#include "check.h"

using namespace orderbook;

static bool same(const std::vector<Trade>& a, const std::vector<Trade>& b) {
    if (a.size() != b.size()) return false;
    for (std::size_t i = 0; i < a.size(); ++i)
        if (a[i].buyOrderId != b[i].buyOrderId || a[i].sellOrderId != b[i].sellOrderId ||
            a[i].price != b[i].price || a[i].quantity != b[i].quantity)
            return false;
    return true;
}

// Sends identical random order flow to both books and requires identical
// trades, best prices and depth after every operation.
void testMatchesReferenceBook(unsigned seed) {
    std::mt19937_64 rng(seed);
    auto pick = [&](int lo, int hi) { return std::uniform_int_distribution<int>(lo, hi)(rng); };
    OrderBook ref;
    FlatOrderBook flat(9000, 11000, 60000);
    uint64_t nextId = 1;
    for (int step = 0; step < 50000 && failures == 0; ++step) {
        std::vector<Trade> a, b;
        auto sink = [&](const Trade& t) { b.push_back(t); };
        const int op = pick(0, 99);
        const Price price = 10000 + pick(-60, 60);
        const auto qty = static_cast<uint64_t>(pick(1, 50));
        const Side side = pick(0, 1) ? Side::Buy : Side::Sell;
        const uint64_t old = static_cast<uint64_t>(pick(1, static_cast<int>(nextId)));
        if (op < 65) {
            a = ref.addLimitOrder(nextId, side, price, qty);
            flat.addLimitOrder(nextId++, side, price, qty, sink);
        } else if (op < 90) {
            CHECK(ref.cancelOrder(old) == flat.cancelOrder(old));
        } else {
            auto r = ref.modifyOrder(old, price, qty);
            CHECK(r.has_value() == flat.modifyOrder(old, price, qty, sink));
            if (r) a = *r;
        }
        CHECK(same(a, b));
        CHECK(ref.bestBid() == flat.bestBid());
        CHECK(ref.bestAsk() == flat.bestAsk());
        CHECK(ref.quantityAt(side, price) == flat.quantityAt(side, price));
    }
}

template <class E, class F>
bool throwsAs(F f) {
    try { f(); } catch (const E&) { return true; }
    return false;
}

void testRejectsBadInput() {
    FlatOrderBook book(100, 200, 2);
    auto none = [](const Trade&) {};
    book.addLimitOrder(1, Side::Buy, 150, 5, none);
    CHECK(throwsAs<std::invalid_argument>([&] { book.addLimitOrder(1, Side::Buy, 150, 5, none); }));
    CHECK(throwsAs<std::invalid_argument>([&] { book.addLimitOrder(2, Side::Buy, 150, 0, none); }));
    CHECK(throwsAs<std::out_of_range>([&] { book.addLimitOrder(2, Side::Buy, 201, 5, none); }));
    CHECK(throwsAs<std::out_of_range>([&] { book.modifyOrder(1, 99, 5, none); }));
    CHECK(book.quantityAt(Side::Buy, 150) == 5);
    book.addLimitOrder(2, Side::Buy, 151, 5, none);
    CHECK(throwsAs<std::length_error>([&] { book.addLimitOrder(3, Side::Buy, 152, 5, none); }));
}

void testRingKeepsOrderAcrossThreads() {
    SpscRing<uint64_t> ring(1024);
    constexpr uint64_t n = 300000;
    std::thread producer([&] {
        for (uint64_t i = 0; i < n; ++i)
            while (!ring.tryPush(i)) std::this_thread::yield();
    });
    bool ordered = true;
    for (uint64_t i = 0, v = 0; i < n; ++i) {
        while (!ring.tryPop(v)) std::this_thread::yield();
        ordered = ordered && v == i;
    }
    producer.join();
    CHECK(ordered);
}

void testFullPoolAndPriority() {
    FlatOrderBook book(100, 200, 2);
    std::vector<Trade> trades;
    auto sink = [&](const Trade& t) { trades.push_back(t); };
    book.addLimitOrder(1, Side::Sell, 150, 10, sink);
    book.addLimitOrder(2, Side::Sell, 150, 10, sink);
    CHECK(book.modifyOrder(1, 150, 8, sink));
    book.addLimitOrder(3, Side::Buy, 150, 3, sink); // full pool, partial fill
    CHECK(trades.size() == 1 && trades[0].sellOrderId == 1 && trades[0].quantity == 3);
    book.addLimitOrder(4, Side::Buy, 150, 18, sink); // frees slots, rests remainder
    CHECK(trades.size() == 3 && book.quantityAt(Side::Buy, 150) == 3 && !book.bestAsk());
    CHECK(throwsAs<std::invalid_argument>([&] { book.addLimitOrder(5, static_cast<Side>(9), 150, 1, sink); }));
    FlatOrderBook big(1, 2, 3);
    big.addLimitOrder(1, Side::Buy, 1, UINT64_MAX, sink);
    CHECK(throwsAs<std::overflow_error>([&] { big.addLimitOrder(2, Side::Buy, 1, 1, sink); }));
    big.addLimitOrder(3, Side::Buy, 2, 1, sink);
    CHECK(throwsAs<std::overflow_error>([&] { big.modifyOrder(3, 1, 1, sink); }));
    CHECK(big.quantityAt(Side::Buy, 1) == UINT64_MAX && big.quantityAt(Side::Buy, 2) == 1);
    CHECK(throwsAs<std::invalid_argument>([] { FlatOrderBook bad(1, 2, UINT32_MAX); }));
    CHECK(throwsAs<std::invalid_argument>([] { FlatOrderBook bad(1, INT64_MAX, 1); }));
}

void testRingBoundaries() {
    SpscRing<int> ring(1);
    int v = 0;
    CHECK(!ring.tryPop(v));
    CHECK(ring.tryPush(42) && !ring.tryPush(43));
    CHECK(ring.tryPop(v) && v == 42 && !ring.tryPop(v));
    for (int i = 0; i < 10000; ++i) { CHECK(ring.tryPush(i)); CHECK(ring.tryPop(v) && v == i); }
    CHECK(throwsAs<std::invalid_argument>([] { SpscRing<int> bad(3); }));
}

int main() {
    testFullPoolAndPriority();
    testRingBoundaries();
    for (unsigned seed = 1; seed <= 5; ++seed) testMatchesReferenceBook(seed);
    testRejectsBadInput();
    testRingKeepsOrderAcrossThreads();
    return report("flat book + ring");
}
