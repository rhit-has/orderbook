#include <iostream>

#include "OrderBook.h"

using namespace orderbook;

// Submits an order and prints every trade it produces, so no fill goes unseen.
static void submit(OrderBook& book, uint64_t id, Side side, Price price, uint64_t quantity) {
    std::cout << "Order #" << id << ": " << (side == Side::Buy ? "Buy " : "Sell ") << quantity
              << " @ " << price << "\n";
    for (const auto& t : book.addLimitOrder(id, side, price, quantity)) {
        std::cout << "  trade: buy#" << t.buyOrderId << " x sell#" << t.sellOrderId << " @ "
                  << t.price << " qty " << t.quantity << "\n";
    }
}

static void printTopOfBook(const OrderBook& book) {
    std::cout << "Best bid: " << book.bestBid().value_or(-1)
              << " | Best ask: " << book.bestAsk().value_or(-1) << "\n\n";
}

// Prices are in cents: 10100 == 101.00.
int main() {
    OrderBook book;

    submit(book, 1, Side::Sell, 10100, 50);
    submit(book, 2, Side::Sell, 10050, 30);
    submit(book, 3, Side::Buy, 9900, 20);
    submit(book, 4, Side::Sell, 10100, 50);
    submit(book, 5, Side::Sell, 9000, 10);  // crosses order 3's bid, fills at 9900
    submit(book, 6, Side::Buy, 9300, 10);
    printTopOfBook(book);

    submit(book, 7, Side::Buy, 10100, 60);  // sweeps #2, then #1 (time priority over #4)
    printTopOfBook(book);
    return 0;
}
