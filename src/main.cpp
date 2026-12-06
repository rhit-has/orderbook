#include <iostream>

#include "OrderBook.h"

using namespace orderbook;

// Prices are in cents: 10100 == 101.00.
int main() {
    OrderBook book;

    book.addLimitOrder(1, Side::Sell, 10100, 50);
    book.addLimitOrder(2, Side::Sell, 10050, 30);
    book.addLimitOrder(3, Side::Buy, 9900, 20);
    book.addLimitOrder(4, Side::Sell, 10100, 50);
    book.addLimitOrder(5, Side::Sell, 9000, 10);
    book.addLimitOrder(6, Side::Buy, 9300, 10);

    std::cout << "Best bid (cents): " << book.bestBid().value_or(-1) << "\n";
    std::cout << "Best ask (cents): " << book.bestAsk().value_or(-1) << "\n";

    auto trades = book.addLimitOrder(7, Side::Buy, 10100, 60);
    std::cout << "Trades generated: " << trades.size() << "\n";
    for (const auto& t : trades) {
        std::cout << "  buy#" << t.buyOrderId << " x sell#" << t.sellOrderId << " @ " << t.price
                  << " qty " << t.quantity << "\n";
    }

    std::cout << "Best ask after match (cents): " << book.bestAsk().value_or(-1) << "\n";
    return 0;
}
