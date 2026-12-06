#include <cassert>
#include <iostream>

#include "OrderBook.h"

using namespace orderbook;

void testRestingOrderNoMatch() {
    OrderBook book;
    auto trades = book.addLimitOrder(1, Side::Buy, 100.0, 10);
    assert(trades.empty());
    assert(book.bestBid().has_value() && *book.bestBid() == 100.0);
}

void testSimpleMatch() {
    OrderBook book;
    book.addLimitOrder(1, Side::Sell, 100.0, 10);
    auto trades = book.addLimitOrder(2, Side::Buy, 100.0, 10);
    assert(trades.size() == 1);
    assert(trades[0].quantity == 10);
    assert(!book.bestAsk().has_value());
}

void testPartialFillAndTimePriority() {
    OrderBook book;
    book.addLimitOrder(1, Side::Sell, 100.0, 5);  // first in time at 100.0
    book.addLimitOrder(2, Side::Sell, 100.0, 5);  // second in time at 100.0
    auto trades = book.addLimitOrder(3, Side::Buy, 100.0, 7);
    assert(trades.size() == 2);
    assert(trades[0].sellOrderId == 1 && trades[0].quantity == 5);
    assert(trades[1].sellOrderId == 2 && trades[1].quantity == 2);
    assert(book.quantityAt(Side::Sell, 100.0) == 3);
}

void testPriceImprovement() {
    OrderBook book;
    book.addLimitOrder(1, Side::Sell, 99.0, 10);  // best ask
    book.addLimitOrder(2, Side::Sell, 101.0, 10);
    auto trades = book.addLimitOrder(3, Side::Buy, 102.0, 10);
    assert(trades.size() == 1);
    assert(trades[0].price == 99.0);  // fills at the resting order's price, not the aggressor's
}

void testCancel() {
    OrderBook book;
    book.addLimitOrder(1, Side::Buy, 100.0, 10);
    assert(book.cancelOrder(1));
    assert(!book.bestBid().has_value());
    assert(!book.cancelOrder(1));  // already gone
}

void testModify() {
    OrderBook book;
    book.addLimitOrder(1, Side::Buy, 100.0, 10);
    assert(book.modifyOrder(1, 99.0, 20));
    assert(*book.bestBid() == 99.0);
    assert(book.quantityAt(Side::Buy, 99.0) == 20);
}

int main() {
    testRestingOrderNoMatch();
    testSimpleMatch();
    testPartialFillAndTimePriority();
    testPriceImprovement();
    testCancel();
    testModify();
    std::cout << "All tests passed.\n";
    return 0;
}
