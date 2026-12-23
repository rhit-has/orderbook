#include <iostream>
#include <stdexcept>

#include "OrderBook.h"

using namespace orderbook;

// Unlike assert, CHECK is never compiled out, so the tests still check
// everything in a Release build.
static int failures = 0;

#define CHECK(cond)                                                                  \
    do {                                                                             \
        if (!(cond)) {                                                               \
            std::cerr << __FILE__ << ":" << __LINE__ << ": CHECK failed: " #cond "\n"; \
            ++failures;                                                              \
        }                                                                            \
    } while (0)

// Prices are in cents: 10000 == 100.00.

void testRestingOrderNoMatch() {
    OrderBook book;
    auto trades = book.addLimitOrder(1, Side::Buy, 10000, 10);
    CHECK(trades.empty());
    CHECK(book.bestBid().has_value() && *book.bestBid() == 10000);
}

void testSimpleMatch() {
    OrderBook book;
    book.addLimitOrder(1, Side::Sell, 10000, 10);
    auto trades = book.addLimitOrder(2, Side::Buy, 10000, 10);
    CHECK(trades.size() == 1);
    CHECK(!trades.empty() && trades[0].quantity == 10);
    CHECK(!book.bestAsk().has_value());
}

void testPartialFillAndTimePriority() {
    OrderBook book;
    book.addLimitOrder(1, Side::Sell, 10000, 5);  // first in time at 100.00
    book.addLimitOrder(2, Side::Sell, 10000, 5);  // second in time at 100.00
    auto trades = book.addLimitOrder(3, Side::Buy, 10000, 7);
    CHECK(trades.size() == 2);
    if (trades.size() == 2) {
        CHECK(trades[0].sellOrderId == 1 && trades[0].quantity == 5);
        CHECK(trades[1].sellOrderId == 2 && trades[1].quantity == 2);
    }
    CHECK(book.quantityAt(Side::Sell, 10000) == 3);
}

void testBookCopiesAreIndependent() {
    OrderBook original;
    original.addLimitOrder(1, Side::Sell, 100, 10);
    OrderBook scenario = original;
    scenario.addLimitOrder(2, Side::Buy, 100, 10);
    CHECK(!scenario.bestAsk());
    CHECK(original.bestAsk() == 100);
    CHECK(original.quantityAt(Side::Sell, 100) == 10);

    const auto trades = original.addLimitOrder(3, Side::Buy, 100, 5);
    CHECK(trades.size() == 1 && trades[0].sellOrderId == 1 && trades[0].quantity == 5);
    CHECK(!original.bestBid());
    CHECK(original.quantityAt(Side::Sell, 100) == 5);

    scenario = original;
    CHECK(original.modifyOrder(1, 100, 2).has_value());
    CHECK(scenario.quantityAt(Side::Sell, 100) == 5);
    CHECK(scenario.cancelOrder(1));
    CHECK(original.quantityAt(Side::Sell, 100) == 2);
}

void testPriceImprovement() {
    OrderBook book;
    book.addLimitOrder(1, Side::Sell, 9900, 10);  // best ask
    book.addLimitOrder(2, Side::Sell, 10100, 10);
    auto trades = book.addLimitOrder(3, Side::Buy, 10200, 10);
    CHECK(trades.size() == 1);
    CHECK(!trades.empty() && trades[0].price == 9900);  // fills at the resting order's price
}

void testCancel() {
    OrderBook book;
    book.addLimitOrder(1, Side::Buy, 10000, 10);
    CHECK(book.cancelOrder(1));
    CHECK(!book.bestBid().has_value());
    CHECK(!book.cancelOrder(1));  // already gone
}

void testModify() {
    OrderBook book;
    book.addLimitOrder(1, Side::Buy, 10000, 10);
    auto result = book.modifyOrder(1, 9900, 20);
    CHECK(result.has_value() && result->empty());
    CHECK(book.bestBid() == 9900);
    CHECK(book.quantityAt(Side::Buy, 9900) == 20);
    CHECK(!book.modifyOrder(42, 9900, 1).has_value());  // unknown id
}

void testModifyThatCrossesReturnsTrades() {
    OrderBook book;
    book.addLimitOrder(1, Side::Sell, 10100, 10);
    book.addLimitOrder(2, Side::Buy, 10000, 4);
    auto result = book.modifyOrder(2, 10100, 4);  // now crosses the ask
    CHECK(result.has_value() && result->size() == 1);
    if (result && result->size() == 1) {
        CHECK((*result)[0].buyOrderId == 2 && (*result)[0].sellOrderId == 1);
        CHECK((*result)[0].quantity == 4 && (*result)[0].price == 10100);
    }
    CHECK(book.quantityAt(Side::Sell, 10100) == 6);
    CHECK(!book.bestBid().has_value());
}

void testDuplicateIdRejected() {
    OrderBook book;
    book.addLimitOrder(1, Side::Buy, 10000, 10);
    bool threw = false;
    try {
        book.addLimitOrder(1, Side::Buy, 9900, 5);
    } catch (const std::invalid_argument&) {
        threw = true;
    }
    CHECK(threw);
    CHECK(book.quantityAt(Side::Buy, 9900) == 0);
    CHECK(book.cancelOrder(1));
    CHECK(!book.bestBid().has_value());
}

// Returns true if calling fn throws std::invalid_argument.
template <typename Fn>
static bool throwsInvalidArgument(Fn fn) {
    try {
        fn();
    } catch (const std::invalid_argument&) {
        return true;
    }
    return false;
}

void testInvalidOrdersRejected() {
    OrderBook book;
    CHECK(throwsInvalidArgument([&] { book.addLimitOrder(1, Side::Buy, 10000, 0); }));
    CHECK(throwsInvalidArgument([&] { book.addLimitOrder(2, Side::Buy, -100, 10); }));
    CHECK(throwsInvalidArgument([&] { book.addLimitOrder(3, Side::Sell, 0, 10); }));
    CHECK(!book.bestBid().has_value() && !book.bestAsk().has_value());
}

void testInvalidModifyKeepsOriginal() {
    OrderBook book;
    book.addLimitOrder(1, Side::Buy, 10000, 10);
    CHECK(throwsInvalidArgument([&] { book.modifyOrder(1, 10000, 0); }));
    CHECK(throwsInvalidArgument([&] { book.modifyOrder(1, -5, 10); }));
    CHECK(book.quantityAt(Side::Buy, 10000) == 10);  // original order still resting
}

void testDepthSnapshot() {
    OrderBook book;
    CHECK(book.depth(Side::Buy, 1).empty());
    book.addLimitOrder(1, Side::Buy, 98, 7);
    book.addLimitOrder(2, Side::Buy, 99, 3);
    book.addLimitOrder(3, Side::Buy, 99, 6);
    book.addLimitOrder(4, Side::Sell, 102, 4);
    book.addLimitOrder(5, Side::Sell, 101, 2);
    const auto bids = book.depth(Side::Buy, 1);
    CHECK(bids.size() == 1 && bids[0].price == 99 && bids[0].quantity == 9 && bids[0].orderCount == 2);
    const auto asks = book.depth(Side::Sell, 10);
    CHECK(asks.size() == 2 && asks[0].price == 101 && asks[1].price == 102);
    CHECK(book.depth(Side::Sell, 0).empty());
    CHECK(throwsInvalidArgument([&] { book.depth(static_cast<Side>(42), 10); }));

    book.addLimitOrder(6, Side::Sell, 99, 4);
    const auto after = book.depth(Side::Buy, 10);
    CHECK(after.size() == 2 && after[0].quantity == 5 && after[0].orderCount == 1 && after[1].price == 98);
    CHECK(!bids.empty() && bids[0].quantity == 9);
}

void testQuantityReductionAndOverflow() {
    OrderBook b;
    b.addLimitOrder(1, Side::Sell, 100, 10);
    b.addLimitOrder(2, Side::Sell, 100, 10);
    b.modifyOrder(1, 100, 5);
    const auto fills = b.addLimitOrder(3, Side::Buy, 100, 3);
    CHECK(fills.size() == 1 && fills[0].sellOrderId == 1);
    b.modifyOrder(1, 100, 6); // increasing loses priority
    const auto next = b.addLimitOrder(4, Side::Buy, 100, 3);
    CHECK(next.size() == 1 && next[0].sellOrderId == 2);
    CHECK(throwsInvalidArgument([&] { b.addLimitOrder(9, static_cast<Side>(42), 100, 1); }));
    OrderBook big;
    big.addLimitOrder(1, Side::Buy, 100, UINT64_MAX);
    big.addLimitOrder(2, Side::Buy, 101, 1);
    bool threw = false;
    try { big.modifyOrder(2, 100, 1); } catch (const std::overflow_error&) { threw = true; }
    CHECK(threw && big.quantityAt(Side::Buy, 100) == UINT64_MAX && big.quantityAt(Side::Buy, 101) == 1);
}

int main() {
    testDepthSnapshot();
    testQuantityReductionAndOverflow();
    testRestingOrderNoMatch();
    testSimpleMatch();
    testPartialFillAndTimePriority();
    testBookCopiesAreIndependent();
    testPriceImprovement();
    testCancel();
    testModify();
    testModifyThatCrossesReturnsTrades();
    testDuplicateIdRejected();
    testInvalidOrdersRejected();
    testInvalidModifyKeepsOriginal();

    if (failures != 0) {
        std::cerr << failures << " check(s) failed.\n";
        return 1;
    }
    std::cout << "All tests passed.\n";
    return 0;
}
