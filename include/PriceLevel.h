#pragma once

#include <cstdint>
#include <deque>
#include <memory>

#include "Order.h"

namespace orderbook {

// Holds all resting orders at a single price, in strict time priority (FIFO).
// This is the piece you'll swap for a flat/array-based structure in the
// Month 2 optimization pass once you've benchmarked it and felt the cost.
class PriceLevel {
public:
    explicit PriceLevel(Price price) : price_(price) {}

    Price price() const { return price_; }
    bool empty() const { return orders_.empty(); }
    uint64_t totalQuantity() const;

    void addOrder(const std::shared_ptr<Order>& order);

    // Returns true if an order with this id was found and removed. This is a
    // linear scan of the level's queue, so it's O(k) in the orders at this price.
    bool removeOrder(uint64_t orderId);

    std::deque<std::shared_ptr<Order>>& orders() { return orders_; }
    const std::deque<std::shared_ptr<Order>>& orders() const { return orders_; }

private:
    Price price_;
    std::deque<std::shared_ptr<Order>> orders_;
};

}  // namespace orderbook
