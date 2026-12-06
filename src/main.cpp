#include <iostream>

#include "OrderBook.h"

using namespace orderbook;

int main() {
    OrderBook book;

    book.addLimitOrder(1, Side::Sell, 101.0, 50);
    book.addLimitOrder(2, Side::Sell, 100.5, 30);
    book.addLimitOrder(3, Side::Buy, 99.0, 20);

    std::cout << "Best bid: " << book.bestBid().value_or(-1) << "\n";
    std::cout << "Best ask: " << book.bestAsk().value_or(-1) << "\n";

    auto trades = book.addLimitOrder(4, Side::Buy, 101.0, 60);
    std::cout << "Trades generated: " << trades.size() << "\n";
    for (const auto& t : trades) {
        std::cout << "  buy#" << t.buyOrderId << " x sell#" << t.sellOrderId << " @ " << t.price
                  << " qty " << t.quantity << "\n";
    }

    std::cout << "Best ask after match: " << book.bestAsk().value_or(-1) << "\n";
    return 0;
}
